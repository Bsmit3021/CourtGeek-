"""Step 8D.3B task 3: prospective outcome collector (prospective-outcome-1). RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_prospective_outcomes collect --store STORE --game-id ID \
        [--summary-fixture FILE]

After a game is final and at least 24 h past its end, read the ESPN summary once (read-only GET, or a
recorded fixture), parse it with the project's own box-score parser, label every athlete that the
game's frozen pregame records name (`prospective_protocol.label`), and write ONE outcome file:

    outcomes/<game>/<finalized stamp>.json   O_EXCL + 0444, own SHA-256, referencing the record SHA-256s

Nothing here edits a prediction record. A missing value stays null (never 0); absence from the box
score is `unknown`, never a DNP; incomplete, unverified or mismatched data is refused. A re-run on an
identical source payload is a duplicate (nothing written); a changed payload writes a new file and
reports the difference (the protocol's correction rule).

Exit codes (as the pregame CLI): 0 written, 2 usage, 3 refused, 4 duplicate, 5 integrity failure.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.services.data.player_box import BoxScoreError, parse_box_score  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import prospective_protocol as pp  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402
from backend.services.research import warehouse_topup as wt  # noqa: E402

VERSION = "prospective-outcomes-8d3b.1"
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
EXIT_OK, EXIT_REFUSED, EXIT_DUPLICATE, EXIT_INTEGRITY = 0, 3, 4, 5
EXCLUDED_STATUS = {"STATUS_POSTPONED": "postponed", "STATUS_CANCELED": "cancelled", "STATUS_CANCELLED": "cancelled",
                   "STATUS_SUSPENDED": "suspended"}


class Refused(Exception):
    def __init__(self, status: str, reason: str, *, integrity: bool = False, **detail: Any):
        super().__init__(f"{status}: {reason}")
        self.status, self.reason, self.integrity, self.detail = status, reason, integrity, detail


# --------------------------------------------------------------------------- inputs


def prediction_records(store: Path, game_id: str) -> List[Dict[str, Any]]:
    """Every pregame record of this game. One that fails verification stops the run (never skipped)."""
    out = []
    for f in sorted((Path(store) / "predictions" / game_id).glob("*/*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError) as exc:
            raise Refused("integrity_failure", f"unreadable record {f.name}: {exc}", integrity=True)
        if not pi.verify_record(rec):
            raise Refused("integrity_failure", f"record {f.name} does not verify", integrity=True)
        if str(rec["game"]["game_id"]) != game_id:
            raise Refused("integrity_failure", f"record {f.name} is for game {rec['game']['game_id']}", integrity=True)
        out.append(rec)
    if not out:
        raise Refused("no_prediction_records", game_id)
    teams = {(r["game"]["home_team_id"], r["game"]["away_team_id"]) for r in out}
    if len(teams) != 1:
        raise Refused("integrity_failure", f"records disagree on the teams: {sorted(teams)}", integrity=True)
    return out


def game_end(payload: Dict[str, Any]) -> str:
    """When the game ended: the latest play wall clock in the same summary. None published -> refused."""
    stamps = []
    for p in payload.get("plays") or []:
        w = p.get("wallclock")
        if w:
            try:
                stamps.append(snaps.parse_time(w))
            except ValueError as exc:
                raise Refused("source_invalid", f"play wallclock {w!r}: {exc}")
    if not stamps:
        raise Refused("game_end_unknown", "summary carries no play wall clock")
    return snaps.iso(max(stamps))


#: Plausibility bounds for first-play evidence. Outside them the evidence is "contradictory" and the
#: scorer excludes the game's records instead of guessing a tip-off.
EARLY_START_MAX = timedelta(hours=2)
LATE_START_MAX = timedelta(hours=6)
MIN_DURATION = timedelta(minutes=90)
MAX_DURATION = timedelta(hours=6)


def tipoff_evidence(payload: Dict[str, Any], scheduled_utc: str, summary: wt.Fetched) -> Dict[str, Any]:
    """Protocol-1 actual tip-off evidence from the same summary (first play wall clock), sealed in the outcome.

    status: "verified"      first play and game end parse and are plausible
            "unavailable"   no play carries a wall clock (protocol: scheduled time applies, flagged)
            "contradictory" implausible start, duration or ordering (the scorer refuses the game)
    """
    out = {"game_id": None, "scheduled_tipoff_utc": scheduled_utc, "first_play_wallclock_utc": None,
           "first_play_id": None, "game_end_utc": None, "source_retrieved_at": summary.retrieved_at,
           "source_payload_sha256": wt.payload_sha(payload), "status": None, "reason": None}
    out["game_id"] = str(((payload.get("header") or {}).get("id")) or "") or None
    plays = [(p.get("id"), snaps.parse_time(p["wallclock"])) for p in payload.get("plays") or [] if p.get("wallclock")]
    if not plays:
        return {**out, "status": "unavailable", "reason": "no_play_wallclock"}
    first_id, first = min(plays, key=lambda x: x[1])
    end = max(t for _, t in plays)
    sched = snaps.parse_time(scheduled_utc)
    out.update(first_play_wallclock_utc=snaps.iso(first), first_play_id=first_id, game_end_utc=snaps.iso(end))
    listed_first = plays[0][1]
    problems = []
    if first < sched - EARLY_START_MAX:
        problems.append("first_play_too_early")
    if first > sched + LATE_START_MAX:
        problems.append("first_play_too_late")
    if not MIN_DURATION <= end - first <= MAX_DURATION:
        problems.append("implausible_duration")
    if listed_first - first > timedelta(minutes=10):
        problems.append("plays_out_of_order")
    if problems:
        return {**out, "status": "contradictory", "reason": ",".join(problems)}
    return {**out, "status": "verified", "reason": None}


def status_name(payload: Dict[str, Any]) -> Optional[str]:
    comps = (payload.get("header") or {}).get("competitions") or [{}]
    return (((comps[0] or {}).get("status") or {}).get("type") or {}).get("name")


# --------------------------------------------------------------------------- collection


def build_outcome(store: Path, game_id: str, summary: wt.Fetched, now: datetime) -> Dict[str, Any]:
    records = prediction_records(store, game_id)
    try:
        retrieved = snaps.parse_time(summary.retrieved_at)
    except (TypeError, ValueError, AttributeError) as exc:
        raise Refused("source_invalid", f"retrieved_at {getattr(summary, 'retrieved_at', None)!r}: {exc}")
    if retrieved > now:
        raise Refused("source_invalid", f"retrieved_at {summary.retrieved_at} is in the future")
    payload = summary.payload
    if not isinstance(payload, dict):
        raise Refused("source_invalid", "summary payload is not an object")
    if status_name(payload) in EXCLUDED_STATUS:
        raise Refused("game_excluded", EXCLUDED_STATUS[status_name(payload)])
    try:
        parsed = parse_box_score(payload)
    except BoxScoreError as exc:
        raise Refused("source_invalid", f"summary parse: {exc}")
    if parsed.game_id != game_id:
        raise Refused("game_mismatch", f"summary is for game {parsed.game_id}", integrity=True)
    if not parsed.is_final:
        raise Refused("game_not_final", f"state={parsed.state} completed={parsed.completed}")
    end = game_end(payload)
    if now < snaps.parse_time(end) + pp.SETTLE_DELAY:
        raise Refused("premature", f"game ended {end}; finalize no earlier than end + 24 h")
    if retrieved < snaps.parse_time(end) + pp.SETTLE_DELAY:
        raise Refused("source_too_early", f"summary retrieved {summary.retrieved_at}, before end + 24 h")

    home, away = records[0]["game"]["home_team_id"], records[0]["game"]["away_team_id"]
    box_teams = {line.espn_team_id for line in parsed.lines} | {u.espn_team_id for u in parsed.unidentified}
    if not box_teams <= {home, away}:
        raise Refused("team_mismatch", f"box teams {sorted(box_teams)} vs records {[home, away]}", integrity=True)
    complete = {t: parsed.has_player_coverage and any(line.espn_team_id == t for line in parsed.lines)
                for t in (home, away)}
    if not any(complete.values()):
        raise Refused("incomplete_box_score", "no player lines for either team")

    lines = {line.athlete_id: line for line in parsed.lines}
    labels: Dict[str, Dict[str, Any]] = {}
    for rec in records:
        for p in rec["players"]:
            aid, team = str(p["athlete_id"]), str(p["team_id"])
            if aid in labels:
                if labels[aid]["team_id"] != team:
                    raise Refused("integrity_failure", f"athlete {aid} on two teams across records", integrity=True)
                continue
            line = lines.get(aid)
            flags: List[str] = []
            box_row = None
            if line is not None and line.espn_team_id != team:
                flags.append(f"box_team_{line.espn_team_id}_differs_from_record_team_{team}")
                line = None                           # an identity mismatch is never scored as this player
            if line is not None:
                minutes = None if line.participation_unconfirmed else line.minutes
                box_row = {"minutes": minutes, "did_not_play": line.did_not_play}
                if line.participation_unconfirmed:
                    flags.append("participation_unconfirmed")
            ev = pp.Evidence(game_status="final", game_end_utc=end, team_box_complete=complete.get(team, False),
                             box_row=box_row, official_inactive=None)
            lab = pp.label(ev, now)
            labels[aid] = {
                "label": lab, "team_id": team, "in_box_score": line is not None,
                "did_not_play": None if line is None else line.did_not_play,
                "dnp_reason": None if line is None else line.dnp_reason,
                # published values only: null stays null, never 0
                "minutes": None if line is None or lab != "played" else line.minutes,
                "pts": None if line is None or lab != "played" else line.pts,
                "reb": None if line is None or lab != "played" else line.reb,
                "ast": None if line is None or lab != "played" else line.ast,
                "source_hash": None if line is None else line.source_hash,
                "flags": flags,
            }
    tip = tipoff_evidence(payload, parsed.date_utc, summary)
    sources = {"actual_tipoff": tip,
               "summary": {"url": SUMMARY_URL, "event": game_id, "retrieved_at": summary.retrieved_at,
                           "payload_sha256": wt.payload_sha(payload), "status_name": status_name(payload),
                           "box_lines": len(parsed.lines), "unidentified_lines": len(parsed.unidentified)},
               "collector": VERSION, "team_box_complete": complete}
    try:
        return pp.outcome_record(game_id, end, now, labels, [r["record_sha256"] for r in records], sources)
    except ValueError as exc:
        raise Refused("contract_refused", str(exc))


def verify_outcome(o: Dict[str, Any]) -> bool:
    body = {k: v for k, v in o.items() if k != "outcome_sha256"}
    return (o.get("schema_version") == "prospective-outcome-1"
            and o.get("outcome_sha256") == pp.hashlib.sha256(pp.canonical(body).encode()).hexdigest())


def write_outcome(store: Path, o: Dict[str, Any]) -> Dict[str, Any]:
    """Write once. Same source payload as an existing file -> duplicate; changed payload -> new file + diff."""
    gid = o["game_id"]
    if not re.fullmatch(r"\d+", gid):
        raise Refused("request_refused", f"bad game id {gid!r}")
    d = Path(store) / "outcomes" / gid
    previous = []
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            prev = json.loads(f.read_text())
        except (OSError, ValueError) as exc:
            raise Refused("integrity_failure", f"unreadable outcome {f.name}: {exc}", integrity=True)
        if not verify_outcome(prev):
            raise Refused("integrity_failure", f"outcome {f.name} does not verify", integrity=True)
        previous.append((f, prev))
    sha = o["sources"]["summary"]["payload_sha256"]
    for f, prev in previous:
        if prev["sources"]["summary"]["payload_sha256"] == sha and \
                sorted(prev["prediction_record_sha256"]) == sorted(o["prediction_record_sha256"]):
            raise Refused("duplicate_outcome_skipped", f.name)
    changes = {}
    if previous:
        last = previous[-1][1]["players"]
        changes = {a: {"before": last.get(a), "after": row} for a, row in o["players"].items() if last.get(a) != row}
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{snaps.parse_time(o['finalized_at_utc']).strftime('%Y%m%dT%H%M%SZ')}.json"
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    except FileExistsError:
        raise Refused("duplicate_outcome_skipped", p.name)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(o, indent=2, sort_keys=True) + "\n")
    return {"path": str(p.relative_to(store)), "supersedes": [f.name for f, _ in previous], "changes": changes}


def collect(store: Path, game_id: str, fetch: Callable[[str], wt.Fetched],
            clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Dict[str, Any]:
    out: Dict[str, Any] = {"version": VERSION, "label": "RESEARCH_ONLY", "game_id": game_id}
    before = {str(f): f.read_bytes() for f in (Path(store) / "predictions" / game_id).glob("*/*.json")}
    try:
        prediction_records(store, game_id)                # verify before spending a request
        try:
            summary = fetch(game_id)
        except Exception as exc:                          # a failed request writes nothing
            raise Refused("source_unavailable", f"{type(exc).__name__}: {exc}")
        if summary is None:
            raise Refused("source_unavailable", "no summary")
        o = build_outcome(store, game_id, summary, clock())
        written = write_outcome(store, o)
    except Refused as r:
        return {**out, "status": r.status, "reason": r.reason, "integrity": r.integrity, **r.detail}
    after = {str(f): f.read_bytes() for f in (Path(store) / "predictions" / game_id).glob("*/*.json")}
    if after != before:                                   # belt and braces: predictions are never touched
        return {**out, "status": "integrity_failure", "reason": "prediction records changed", "integrity": True}
    counts: Dict[str, int] = {}
    for row in o["players"].values():
        counts[row["label"]] = counts.get(row["label"], 0) + 1
    return {**out, "status": "ok", "outcome_record": written["path"], "outcome_sha256": o["outcome_sha256"],
            "game_end_utc": o["game_end_utc"], "finalized_at_utc": o["finalized_at_utc"], "labels": counts,
            "prediction_records": len(o["prediction_record_sha256"]), "supersedes": written["supersedes"],
            "changes": written["changes"]}


def exit_code(r: Dict[str, Any]) -> int:
    if r["status"] == "ok":
        return EXIT_OK
    if r.get("integrity"):
        return EXIT_INTEGRITY
    if r["status"] == "duplicate_outcome_skipped":
        return EXIT_DUPLICATE
    return EXIT_REFUSED


# --------------------------------------------------------------------------- sources


def fixture_fetch(path: Path) -> Callable[[str], wt.Fetched]:
    """A recorded summary: {"retrieved_at": ISO, "payload": <ESPN summary>} (the capture convention)."""
    def get(_gid: str) -> wt.Fetched:
        x = json.loads(Path(path).read_text())
        return wt.Fetched(x["payload"], x["retrieved_at"])
    return get


def live_fetch(gid: str) -> wt.Fetched:  # pragma: no cover - network; never used in tests
    from backend.scripts import research_pregame_snapshot as collector
    payload = collector.get(SUMMARY_URL, event=gid)
    return wt.Fetched(payload, snaps.iso(datetime.now(timezone.utc)))


def main(argv: Optional[Sequence[str]] = None, *, fetch: Optional[Callable[[str], wt.Fetched]] = None,
         clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("collect",))
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--game-id", required=True)
    p.add_argument("--summary-fixture", type=Path, help="recorded summary instead of a live read-only GET")
    a = p.parse_args(argv)
    if not re.fullmatch(r"\d+", a.game_id):
        p.error("--game-id must be an ESPN numeric id")
    from backend.scripts import research_pregame_snapshot as collector
    collector.check_store(a.store)
    get = fetch or (fixture_fetch(a.summary_fixture) if a.summary_fixture else live_fetch)
    r = collect(a.store, a.game_id, get, clock)
    code = exit_code(r)
    print(json.dumps({**r, "exit_code": code}, indent=2, sort_keys=True, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
