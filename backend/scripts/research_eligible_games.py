"""Step 8D.3B task 5A: independent eligible-games ledger for prospective-protocol-1. RESEARCH_ONLY.

    # read the ESPN scoreboard for Eastern dates (read-only GETs) and append what was seen
    .venv/bin/python -m backend.scripts.research_eligible_games scan --ledger DIR --dates 20261112 20261113

    # replay the ledger into the scorer's --eligible-games contract (write-once file)
    .venv/bin/python -m backend.scripts.research_eligible_games export --ledger DIR --freeze-utc ISO --as-of ISO --out FILE

The ledger is the capture-rate DENOMINATOR, so it never reads predictions, snapshots or outcomes:
a game nobody predicted is still in it. Every scan appends hash-chained lines to `ledger.jsonl`:

    scan_ok / scan_failed      one per Eastern date read (provider outages are recorded, not skipped)
    game_observed              first time a game id is seen (its first-observed time is kept forever)
    game_changed               any later change of tip-off, teams, status or season type (with before/after)
    duplicate_in_payload       the same id twice in one response with different content

`export` replays the chain and is fail-closed: a date in the evaluation range that was never read
successfully after it settled, or a game that tipped but was never seen final, postponed or
cancelled, makes the ledger INCOMPLETE. An incomplete export is still printed for monitoring but no
file is written, and `research_prospective_score analyze --ledger` refuses it.

Eligibility (protocol-1 game_eligible): both teams NBA franchises (All-Star and exhibitions out);
season type regular (2), playoffs (3) or play-in (5); tip-off after the freeze; final by the
warehouse loader's own rule (state "post", completed true, no abandoned token in the status name);
postponed, suspended, cancelled and forfeited games are excluded and listed. Missing or
contradictory status fields leave a game unresolved (fail-closed). A rescheduled game keeps its id and its
LATEST scheduled tip-off; every earlier time stays in its history.

Exit codes: 0 done, 2 usage, 3 refused / incomplete, 4 output exists, 5 ledger integrity failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.scripts.build_roster_index import FRANCHISES  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402

VERSION = "eligible-games-ledger-8d3b.1"
SCHEMA = "eligible-games-ledger-1"
EASTERN = ZoneInfo("America/New_York")
SEASON_TYPES = {2: "regular", 3: "playoffs", 5: "play_in"}
#: The production rule (`espn_loader.ESPNLoader.parse_event`, `espn.client.validate_scoreboard`): a game is
#: final when state == "post" and completed is True and the status name carries none of these tokens.
ABANDONED_TOKENS = {"POSTPONED": "postponed", "CANCELED": "cancelled", "CANCELLED": "cancelled",
                    "SUSPENDED": "suspended", "FORFEIT": "forfeit"}
STATES = ("pre", "in", "post")


def status_class(rec: Dict[str, Any]) -> Tuple[str, str]:
    """("final" | "excluded" | "pending" | "invalid", reason) for one ledger game record.

    Same interpretation as the warehouse loader; anything missing, unexpected or contradictory is
    "invalid" and stays unresolved (it never enters the denominator and never counts as excluded).
    """
    name, state, completed = rec.get("status_name"), rec.get("state"), rec.get("completed")
    if isinstance(name, str):
        hit = next((r for t, r in ABANDONED_TOKENS.items() if t in name), None)
        if hit:
            return "excluded", hit
    if not isinstance(name, str) or not name or state not in STATES or type(completed) is not bool:
        return "invalid", "status_fields_missing_or_unexpected"
    if state == "post" and completed:
        return "final", name
    if state == "post":
        return "invalid", "post_but_not_completed"
    if completed:
        return "invalid", f"completed_but_state_{state}"
    return "pending", state


def is_final(rec: Optional[Dict[str, Any]]) -> bool:
    return bool(rec) and status_class(rec)[0] == "final"


#: A date counts as read only by a successful scan at least this long after the date ends (ET).
SETTLE = timedelta(hours=24)
EXIT_OK, EXIT_REFUSED, EXIT_EXISTS, EXIT_INTEGRITY = 0, 3, 4, 5


class LedgerCorrupt(Exception):
    pass


def _canon(doc: Any) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha(doc: Any) -> str:
    return hashlib.sha256(_canon(doc).encode()).hexdigest()


# --------------------------------------------------------------------------- ledger file


class Ledger:
    """Append-only, hash-chained JSONL. Lines are never rewritten; a broken chain is an integrity failure."""

    def __init__(self, root: Path, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.root, self.clock = Path(root), clock
        self.path = self.root / "ledger.jsonl"

    def lines(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        out, prev = [], None
        for i, raw in enumerate(self.path.read_text().splitlines()):
            try:
                line = json.loads(raw)
            except ValueError as exc:
                raise LedgerCorrupt(f"line {i + 1} unreadable: {exc}")
            body = {k: v for k, v in line.items() if k != "line_sha256"}
            if line.get("seq") != i or line.get("prev_sha256") != prev or line.get("line_sha256") != _sha(body):
                raise LedgerCorrupt(f"hash chain broken at line {i + 1}")
            prev = line["line_sha256"]
            out.append(line)
        return out

    def append(self, events: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
        existing = self.lines()
        seq, prev = len(existing), (existing[-1]["line_sha256"] if existing else None)
        self.root.mkdir(parents=True, exist_ok=True)
        written = []
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        with os.fdopen(fd, "a") as f:
            for e in events:
                line = {"schema_version": SCHEMA, "seq": seq, "prev_sha256": prev, "logged_at_utc": snaps.iso(self.clock()), **e}
                line["line_sha256"] = _sha(line)
                f.write(_canon(line) + "\n")
                seq, prev = seq + 1, line["line_sha256"]
                written.append(line)
        return written


# --------------------------------------------------------------------------- scan


def _games(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Game identity from the collector's own parser, plus the event's season type (not in Game)."""
    raw: Dict[str, List[Dict[str, Any]]] = {}
    for ev in (payload or {}).get("events") or []:
        raw.setdefault(str(ev.get("id")), []).append(ev)
    out, dups = {}, []
    for gid, evs in sorted(raw.items()):
        recs = []
        for ev in evs:                                 # each copy through the collector's own parser
            parsed = snaps.parse_schedule({"events": [ev]})
            if parsed:
                comp = (ev.get("competitions") or [{}])[0] or {}
                st = ((ev.get("status") or comp.get("status") or {}).get("type") or {})   # as the loader reads it
                recs.append({**parsed[0].record(), "state": st.get("state"), "status_name": st.get("name"),
                             "completed": st.get("completed"), "season_type": (ev.get("season") or {}).get("type")})
        if not recs:
            continue
        out[gid] = recs[0]                             # the first copy; any differing copy is logged
        dups += [{"first": recs[0], "other": r} for r in recs[1:] if r != recs[0]]
    return {"games": out, "duplicates": dups}


def scan(ledger: Ledger, dates: Sequence[str], fetch: Callable[[str], Dict[str, Any]]) -> Dict[str, Any]:
    known = state(ledger.lines())["games"]
    summary = {"ok": [], "failed": [], "observed": [], "changed": [], "duplicates": []}
    for d in dates:
        if not re.fullmatch(r"\d{8}", d):
            raise ValueError(f"bad date {d!r}")
        try:
            payload = fetch(d)
            if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
                raise ValueError("scoreboard payload has no events list")
            parsed = _games(payload)
        except Exception as exc:                       # an outage is evidence, never a silent gap
            ledger.append([{"event": "scan_failed", "date_et": d, "retrieved_at_utc": snaps.iso(ledger.clock()),
                            "error": f"{type(exc).__name__}: {exc}"}])
            summary["failed"].append(d)
            continue
        t = snaps.iso(ledger.clock())
        events: List[Dict[str, Any]] = [{"event": "scan_ok", "date_et": d, "retrieved_at_utc": t,
                                         "payload_sha256": _sha(payload), "game_ids": sorted(parsed["games"])}]
        for dup in parsed["duplicates"]:
            events.append({"event": "duplicate_in_payload", "date_et": d, "retrieved_at_utc": t, **dup})
            summary["duplicates"].append(dup["first"]["game_id"])
        for gid, rec in sorted(parsed["games"].items()):
            prev = known.get(gid)
            if prev is None:
                events.append({"event": "game_observed", "game": rec, "retrieved_at_utc": t, "date_et": d})
                summary["observed"].append(gid)
            elif prev["latest"] != rec:
                events.append({"event": "game_changed", "game": rec, "previous": prev["latest"],
                               "changed_fields": sorted(k for k in rec if rec[k] != prev["latest"].get(k)),
                               "retrieved_at_utc": t, "date_et": d})
                summary["changed"].append(gid)
            known[gid] = {"latest": rec}
        ledger.append(events)
        summary["ok"].append(d)
    return summary


# --------------------------------------------------------------------------- replay + export


def state(lines: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    games: Dict[str, Dict[str, Any]] = {}
    scans: Dict[str, List[str]] = {}
    failures: Dict[str, List[str]] = {}
    for e in lines:
        if e["event"] == "scan_ok":
            scans.setdefault(e["date_et"], []).append(e["retrieved_at_utc"])
        elif e["event"] == "scan_failed":
            failures.setdefault(e["date_et"], []).append(e["retrieved_at_utc"])
        elif e["event"] == "game_observed":
            gid = e["game"]["game_id"]
            if gid in games:
                raise LedgerCorrupt(f"game {gid} observed twice")
            games[gid] = {"first_observed_at_utc": e["retrieved_at_utc"], "latest": e["game"],
                          "last_seen_at_utc": e["retrieved_at_utc"], "history": []}
        elif e["event"] == "game_changed":
            g = games.get(e["game"]["game_id"])
            if g is None:
                raise LedgerCorrupt(f"change for unobserved game {e['game']['game_id']}")
            g["history"].append({"at": e["retrieved_at_utc"], "changed_fields": e["changed_fields"],
                                 "previous": e["previous"]})
            g["latest"], g["last_seen_at_utc"] = e["game"], e["retrieved_at_utc"]
    for e in lines:                                   # last time each game appeared in a successful scan
        if e["event"] == "scan_ok":
            for gid in e["game_ids"]:
                if gid in games and e["retrieved_at_utc"] > games[gid]["last_seen_at_utc"]:
                    games[gid]["last_seen_at_utc"] = e["retrieved_at_utc"]
    return {"games": games, "scans": scans, "failures": failures}


def _et_date(t: datetime) -> str:
    return t.astimezone(EASTERN).strftime("%Y%m%d")


def _date_settled_at(d: str) -> datetime:
    day = datetime.strptime(d, "%Y%m%d").replace(tzinfo=EASTERN)
    return (day + timedelta(days=1)).astimezone(timezone.utc) + SETTLE


def date_range(freeze: datetime, as_of: datetime) -> List[str]:
    """Every Eastern date from the freeze to `as_of`, from the calendar alone (never from past scans)."""
    out, d, last = [], _et_date(freeze), _et_date(as_of)
    while d <= last:
        out.append(d)
        d = (datetime.strptime(d, "%Y%m%d") + timedelta(days=1)).strftime("%Y%m%d")
    return out


def unsettled_dates(st: Dict[str, Any], freeze: datetime, as_of: datetime) -> List[Dict[str, Any]]:
    """Settled dates (ended + 24 h before `as_of`) with no successful read made after they settled."""
    out = []
    for d in date_range(freeze, as_of):
        settled_at = _date_settled_at(d)
        if settled_at <= as_of and not any(snaps.parse_time(t) >= settled_at for t in st["scans"].get(d, [])):
            out.append({"date_et": d, "failed_reads": len(st["failures"].get(d, [])),
                        "successful_reads": len(st["scans"].get(d, []))})
    return out


#: Backlog dates re-read per cycle on top of the rolling window (oldest first).
BACKLOG_LIMIT = 7


def backlog(lines: Sequence[Dict[str, Any]], freeze: datetime, now: datetime, *, skip: Sequence[str] = (),
            limit: int = BACKLOG_LIMIT) -> Dict[str, Any]:
    """Which older dates still need a settled read: `dates_without_settled_read` as of now, minus the
    dates this cycle already reads (`skip`), oldest first, at most `limit`. A date read successfully
    after it settled never comes back, so recovered dates cost no further provider requests."""
    pending = [u["date_et"] for u in unsettled_dates(state(lines), freeze, now) if u["date_et"] not in set(skip)]
    return {"dates": pending[:limit], "outstanding": len(pending)}


def export(lines: Sequence[Dict[str, Any]], freeze: datetime, as_of: datetime) -> Dict[str, Any]:
    st = state(lines)
    eligible, excluded, unresolved, corrections = [], {}, [], {}
    for gid, g in sorted(st["games"].items()):
        cur = g["latest"]
        tip = snaps.parse_time(cur["scheduled_tipoff_utc"])
        if g["history"]:
            corrections[gid] = g["history"]
        if not freeze < tip <= as_of:
            continue
        teams = (cur["home_team_id"], cur["away_team_id"])
        if not all(t in FRANCHISES for t in teams):
            excluded[gid] = "not_two_nba_franchises"
        elif cur.get("season_type") not in SEASON_TYPES:
            excluded[gid] = f"season_type_{cur.get('season_type')}"
        elif status_class(cur)[0] == "excluded":
            excluded[gid] = status_class(cur)[1]
        elif status_class(cur)[0] == "final":
            eligible.append({"game_id": gid, "scheduled_tipoff_utc": cur["scheduled_tipoff_utc"],
                             "season_type": cur["season_type"], "home_team_id": teams[0], "away_team_id": teams[1],
                             "first_observed_at_utc": g["first_observed_at_utc"],
                             "schedule_corrections": len(g["history"])})
        else:
            unresolved.append({"game_id": gid, "scheduled_tipoff_utc": cur["scheduled_tipoff_utc"],
                               "state": cur["state"], "status_name": cur["status_name"],
                               "completed": cur.get("completed"), "status_class": list(status_class(cur)),
                               "last_seen_at_utc": g["last_seen_at_utc"]})
    # every Eastern date in range must have one successful read made after the date settled
    unsettled = unsettled_dates(st, freeze, as_of)
    # games of dates not yet settled at as_of: the denominator is not final for them
    open_dates = sorted({_et_date(snaps.parse_time(x["scheduled_tipoff_utc"])) for x in eligible + unresolved
                         if _date_settled_at(_et_date(snaps.parse_time(x["scheduled_tipoff_utc"]))) > as_of})
    complete = not unsettled and not unresolved and not open_dates
    return {"version": VERSION, "freeze_utc": snaps.iso(freeze), "as_of_utc": snaps.iso(as_of), "complete": complete,
            "eligible_games": eligible, "excluded": excluded, "unresolved": unresolved,
            "dates_without_settled_read": unsettled, "dates_not_yet_settled": open_dates,
            "schedule_corrections": corrections, "ledger_lines": len(lines),
            "ledger_head_sha256": lines[-1]["line_sha256"] if lines else None}


def load_export(ledger_dir: Path, freeze: datetime, as_of: datetime) -> Dict[str, Any]:
    return export(Ledger(ledger_dir).lines(), freeze, as_of)


# --------------------------------------------------------------------------- CLI


def live_fetch(date_et: str) -> Dict[str, Any]:  # pragma: no cover - network; tests inject a fake
    from backend.scripts import research_pregame_snapshot as collector
    return collector.get(collector.SCOREBOARD_URL, dates=date_et, limit=1000)


def main(argv: Optional[Sequence[str]] = None, *, fetch: Optional[Callable[[str], Dict[str, Any]]] = None,
         clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--ledger", type=Path, required=True)
    s.add_argument("--dates", nargs="+", required=True, help="Eastern dates YYYYMMDD")
    e = sub.add_parser("export")
    e.add_argument("--ledger", type=Path, required=True)
    e.add_argument("--freeze-utc", required=True)
    e.add_argument("--as-of", required=True)
    e.add_argument("--out", type=Path, help="write the eligible-games list here (only when complete)")
    a = p.parse_args(argv)
    from backend.scripts import research_pregame_snapshot as collector
    collector.check_store(a.ledger)
    ledger = Ledger(a.ledger, clock=clock)
    try:
        if a.mode == "scan":
            if not all(re.fullmatch(r"\d{8}", d) for d in a.dates):
                p.error("--dates must be YYYYMMDD")
            r = {"status": "ok", **scan(ledger, a.dates, fetch or live_fetch)}
            code = EXIT_OK if not r["failed"] else EXIT_REFUSED
            if r["failed"]:
                r["status"] = "provider_failure"
        else:
            try:
                freeze, as_of = snaps.parse_time(a.freeze_utc), snaps.parse_time(a.as_of)
            except ValueError as exc:
                p.error(str(exc))
            r = export(ledger.lines(), freeze, as_of)
            r["status"], code = ("ok", EXIT_OK) if r["complete"] else ("ledger_incomplete", EXIT_REFUSED)
            if a.out and r["complete"]:
                try:
                    fd = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
                except FileExistsError:
                    r["status"], code = "output_exists", EXIT_EXISTS
                else:
                    with os.fdopen(fd, "w") as f:
                        f.write(json.dumps(r["eligible_games"], indent=2, sort_keys=True) + "\n")
                    r["written"] = str(a.out)
    except LedgerCorrupt as exc:
        r, code = {"status": "integrity_failure", "reason": str(exc)}, EXIT_INTEGRITY
    print(json.dumps({**r, "exit_code": code}, indent=2, sort_keys=True, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
