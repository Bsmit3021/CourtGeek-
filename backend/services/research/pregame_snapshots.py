"""Step 8D.3A: prospective pregame snapshot collection. RESEARCH_ONLY.

Captures, before tip-off, what could actually be known about an upcoming NBA
game: the scheduled game, each team's ESPN roster (athlete ids) and ESPN's
league injury report, with retrieval timestamps and provenance. Nothing here
reads a box score, the warehouse, or a model; nothing is published.

Store layout (outside the warehouse and the public data folder)::

    <store>/ledger.jsonl                         append-only event log
    <store>/snapshots/<game_id>/<window>.json    one immutable snapshot per window

A snapshot is written with O_EXCL and made read-only; a second capture of the
same (game, window) is refused and logged, never overwritten. Snapshots are
never backdated: `captured_at` is the clock reading taken when the sources were
read, and a capture at or after tip-off is refused.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

SCHEMA_VERSION = "pregame-snapshot-2"
COLLECTOR_VERSION = "pregame-collector-8d3b.1"
LABEL = "RESEARCH_ONLY"
WINDOWS = {"T-90": timedelta(minutes=90), "T-30": timedelta(minutes=30)}
TOLERANCE = timedelta(minutes=10)
CANDIDATE_SOURCE = "espn_team_roster_pregame"
_ID_IN_HREF = re.compile(r"/id/(\d+)(?:/|$)")


class Refused(Exception):
    """A capture that must not be written (post-tip, not pregame, ...)."""


# --------------------------------------------------------------------------- time


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s: str) -> datetime:
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}\+", s):
        s = s.replace("+", ":00+", 1)
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError(f"timestamp without a timezone: {s}")
    return t.astimezone(timezone.utc)


def window_status(window: str, tipoff: datetime, captured: datetime) -> str:
    """on_time | early | late; raises Refused at or after tip-off (never a 'pregame' snapshot)."""
    if captured >= tipoff:
        raise Refused(f"capture at {iso(captured)} is not before tip-off {iso(tipoff)}")
    target = tipoff - WINDOWS[window]
    if captured < target - TOLERANCE:
        return "early"
    if captured > target + TOLERANCE:
        return "late"
    return "on_time"


def due_windows(tipoff: datetime, now: datetime) -> List[str]:
    """Windows whose target (minus tolerance) has arrived, while still pregame."""
    if now >= tipoff:
        return []
    return [w for w, d in WINDOWS.items() if now >= tipoff - d - TOLERANCE]


# --------------------------------------------------------------------------- sources


@dataclass
class Fetched:
    """One source read: payload or error, with its own retrieval time and digest."""
    source: str
    url: str
    retrieved_at: Optional[datetime]
    payload: Any = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.payload is not None

    def provenance(self) -> Dict[str, Any]:
        body = None if self.payload is None else json.dumps(self.payload, sort_keys=True, separators=(",", ":"))
        return {"source": self.source, "url": self.url, "ok": self.ok, "error": self.error,
                "retrieved_at": None if self.retrieved_at is None else iso(self.retrieved_at),
                "payload_sha256": None if body is None else hashlib.sha256(body.encode()).hexdigest()}


def read(source: str, url: str, fn: Callable[[], Any], clock: Callable[[], datetime]) -> Fetched:
    try:
        payload = fn()
        t = clock()
        if payload is None:
            return Fetched(source, url, t, None, "empty response")
        return Fetched(source, url, t, payload)
    except Exception as exc:                      # a failed source is evidence, not a crash
        return Fetched(source, url, clock(), None, f"{type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------- schedule


@dataclass(frozen=True)
class Game:
    game_id: str
    home_team_id: str
    away_team_id: str
    tipoff: datetime
    state: str           # ESPN status.type.state: pre | in | post
    status_name: str     # e.g. STATUS_SCHEDULED, STATUS_POSTPONED

    def record(self) -> Dict[str, Any]:
        return {"game_id": self.game_id, "home_team_id": self.home_team_id, "away_team_id": self.away_team_id,
                "scheduled_tipoff_utc": iso(self.tipoff), "state": self.state, "status_name": self.status_name}


def parse_schedule(payload: Dict[str, Any]) -> List[Game]:
    games = []
    for ev in (payload or {}).get("events") or []:
        comp = (ev.get("competitions") or [{}])[0]
        sides = {c.get("homeAway"): str((c.get("team") or {}).get("id") or "") for c in comp.get("competitors") or []}
        status = ((ev.get("status") or {}).get("type") or {})
        if not ev.get("id") or not sides.get("home") or not sides.get("away") or not (comp.get("date") or ev.get("date")):
            continue
        games.append(Game(str(ev["id"]), sides["home"], sides["away"], parse_time(comp.get("date") or ev["date"]),
                          str(status.get("state") or ""), str(status.get("name") or "")))
    return sorted(games, key=lambda g: (g.tipoff, g.game_id))


# --------------------------------------------------------------------------- identity


def normalize_name(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", " ", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", " ", s)
    return " ".join(s.split())


def parse_roster(payload: Dict[str, Any], team_id: str) -> List[Dict[str, Any]]:
    """Athlete rows from ESPN's team roster; raises ValueError if the payload is not this team's."""
    team = (payload or {}).get("team") or {}
    if str(team.get("id")) != team_id:
        raise ValueError(f"roster payload is for team {team.get('id')}, expected {team_id}")
    out = []
    for a in payload.get("athletes") or []:
        aid = str((a or {}).get("id") or "")
        name = (a or {}).get("displayName")
        if aid.isdigit() and isinstance(name, str) and name.strip():
            out.append({"athlete_id": aid, "name": name.strip()})
    if not out:
        raise ValueError(f"team {team_id}: empty roster")
    return sorted(out, key=lambda r: int(r["athlete_id"]))


def injury_entries(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flatten ESPN's league injury report. athlete_id comes only from the player-card link, if any."""
    out = []
    for block in (payload or {}).get("injuries") or []:
        team_id = str(block.get("id") or "")
        for e in block.get("injuries") or []:
            a = e.get("athlete") or {}
            ids = {m.group(1) for link in a.get("links") or [] for m in [_ID_IN_HREF.search(str(link.get("href") or ""))] if m}
            out.append({"team_id": team_id, "team_name": block.get("displayName"), "name": a.get("displayName"),
                        "link_athlete_id": ids.pop() if len(ids) == 1 else None,
                        "link_ids_conflict": len(ids) > 0, "status": e.get("status"),
                        "espn_date": e.get("date"), "short_comment": e.get("shortComment")})
    return out


def match_injuries(rosters: Dict[str, List[Dict[str, Any]]], entries: Sequence[Dict[str, Any]]):
    """Map injury entries onto roster athlete ids, conservatively.

    verified_id:       link id is on that team's pregame roster (and the name agrees)
    name_unique_team:  no usable id; the normalized name matches exactly one rostered player of that team
    unresolved:        anything else (id elsewhere / not rostered / name mismatch / ambiguous / no team roster)
    """
    by_id = {r["athlete_id"]: (t, r) for t, rows in rosters.items() for r in rows}
    matched: Dict[str, Dict[str, Any]] = {}
    unresolved: List[Dict[str, Any]] = []
    for e in entries:
        team, aid, name = e["team_id"], e["link_athlete_id"], e["name"] or ""
        why, hit = None, None
        if team not in rosters:
            why = "team_roster_unavailable"
        elif aid and not e["link_ids_conflict"]:
            if aid in by_id and by_id[aid][0] == team:
                if normalize_name(by_id[aid][1]["name"]) == normalize_name(name):
                    hit = (aid, "verified_id")
                else:
                    why = "id_name_disagree"
            elif aid in by_id:
                why = "id_on_other_team_roster"
            else:
                why = "id_not_on_any_pregame_roster"
        else:
            cands = [r for r in rosters[team] if normalize_name(r["name"]) == normalize_name(name)]
            if len(cands) == 1:
                hit = (cands[0]["athlete_id"], "name_unique_team")
            else:
                why = "name_ambiguous" if cands else "name_not_on_team_roster"
        if why:
            unresolved.append({**e, "reason": why})
            continue
        if hit[0] in matched:                       # two reports for one athlete: keep neither silently
            unresolved.append({**e, "reason": "duplicate_report_for_athlete"})
            continue
        matched[hit[0]] = {"status": e["status"], "match": hit[1], "espn_date": e["espn_date"],
                           "short_comment": e["short_comment"]}
    return matched, unresolved


# --------------------------------------------------------------------------- snapshot


def canonical(doc: Any) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def content_sha256(snapshot: Dict[str, Any]) -> str:
    return hashlib.sha256(canonical({k: v for k, v in snapshot.items() if k != "snapshot_sha256"}).encode()).hexdigest()


def verify(snapshot: Dict[str, Any]) -> bool:
    return snapshot.get("schema_version") == SCHEMA_VERSION and snapshot.get("snapshot_sha256") == content_sha256(snapshot)


def build_snapshot(game: Game, window: str, captured: datetime, schedule: Fetched,
                   rosters: Dict[str, Fetched], injuries: Fetched, *, dry_run: bool = False,
                   run: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pure: the same inputs give the same bytes. Raises Refused if anything is not pregame."""
    if game.state != "pre":
        raise Refused(f"game {game.game_id} state is {game.state!r}, not pregame")
    status = "dry_run" if dry_run else window_status(window, game.tipoff, captured)
    if captured >= game.tipoff:
        raise Refused("capture is not before tip-off")
    for f in (schedule, injuries, *rosters.values()):
        if f.retrieved_at is not None and (f.retrieved_at > captured or f.retrieved_at >= game.tipoff):
            raise Refused(f"{f.source} retrieved at {iso(f.retrieved_at)}, after the capture time or tip-off")

    parsed: Dict[str, List[Dict[str, Any]]] = {}
    roster_state: Dict[str, Dict[str, Any]] = {}
    for team in (game.home_team_id, game.away_team_id):
        f = rosters[team]
        state = {"provenance": f.provenance(), "status": "unavailable" if not f.ok else "ok", "error": f.error}
        if f.ok:
            try:
                parsed[team] = parse_roster(f.payload, team)
                state["players"] = len(parsed[team])
            except ValueError as exc:
                state.update(status="invalid", error=str(exc))
        roster_state[team] = state
    both = set(a["athlete_id"] for a in parsed.get(game.home_team_id, [])) & \
        set(a["athlete_id"] for a in parsed.get(game.away_team_id, []))

    injury_ok = injuries.ok
    matched, unresolved = match_injuries(parsed, injury_entries(injuries.payload)) if injury_ok else ({}, [])
    game_teams = {game.home_team_id, game.away_team_id}
    unresolved = [u for u in unresolved if u["team_id"] in game_teams]

    players = []
    for team, rows in sorted(parsed.items()):
        for r in rows:
            inj = matched.get(r["athlete_id"])
            players.append({
                "athlete_id": r["athlete_id"], "name": r["name"], "team_id": team,
                "team_membership": "roster_conflict" if r["athlete_id"] in both else "verified_pregame_roster",
                "injury_status": inj["status"] if inj else (None if injury_ok else "unknown"),
                "injury_match": inj["match"] if inj else ("none_reported" if injury_ok else "report_unavailable"),
                "injury_espn_date": inj["espn_date"] if inj else None,
            })
    snap = {
        "schema_version": SCHEMA_VERSION, "label": LABEL, "dry_run": dry_run,
        "collection": {"collector_version": COLLECTOR_VERSION, **(run or {})},
        # Reserved for a later step: frozen-model feature snapshot, model file hashes and prediction
        # timestamp. Never filled from data observed after captured_at_utc.
        "inference": None,
        "source_use": "ESPN free-text injury comments and raw responses are not stored; payload hashes only",
        "game": game.record(), "window": window, "window_status": status,
        "target_capture_utc": iso(game.tipoff - WINDOWS[window]) if window in WINDOWS else None,
        "captured_at_utc": iso(captured),
        "minutes_before_tipoff": round((game.tipoff - captured).total_seconds() / 60, 2),
        "candidate_population_source": CANDIDATE_SOURCE,
        "sources": {"schedule": schedule.provenance(), "injuries": injuries.provenance(),
                    "rosters": {t: s for t, s in sorted(roster_state.items())}},
        "coverage": {"rosters_ok": sorted(parsed), "rosters_missing": sorted(game_teams - set(parsed)),
                     "injury_report": "ok" if injury_ok else "unavailable",
                     "players": len(players), "roster_conflicts": len(both),
                     "injuries_unresolved": len(unresolved)},
        "players": sorted(players, key=lambda p: (p["team_id"], int(p["athlete_id"]))),
        "unresolved_injury_entries": sorted(
            [{k: u[k] for k in ("team_id", "name", "link_athlete_id", "status", "espn_date", "reason")} for u in unresolved],
            key=lambda u: (u["team_id"], str(u["name"]))),
        "not_captured": ["starting lineups", "minutes restrictions", "official NBA injury report (PDF)",
                         "inactive list (published ~30 min before tip)", "two-way/G-League assignment status"],
    }
    snap["coverage"]["injuries_matched_verified_id"] = sum(1 for p in snap["players"] if p["injury_match"] == "verified_id")
    snap["coverage"]["injuries_matched_name_only"] = sum(1 for p in snap["players"] if p["injury_match"] == "name_unique_team")
    snap["snapshot_sha256"] = content_sha256(snap)
    return snap


# --------------------------------------------------------------------------- store


@dataclass
class Store:
    root: Path
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    #: Run metadata (GitHub run id/attempt, workflow, commit) stamped on every event and snapshot.
    run: Dict[str, Any] = field(default_factory=dict)
    #: Writer-specific ledger file name. Concurrent writers each append to their own shard, so
    #: merging two writers' commits never edits the same file.
    shard: Optional[str] = None

    @property
    def ledger(self) -> Path:
        if self.shard is None:
            return self.root / "ledger.jsonl"
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", self.shard):
            raise ValueError("bad ledger shard")
        return self.root / "ledger" / f"{self.shard}.jsonl"

    def window_dir(self, game_id: str, window: str) -> Path:
        if not re.fullmatch(r"\d+", game_id) or not re.fullmatch(r"[A-Za-z0-9_-]+", window):
            raise ValueError("bad game id or window")
        return self.root / "snapshots" / game_id / window

    def path(self, game_id: str, window: str, captured_at: str) -> Path:
        """Immutable identifier: game id / target window / capture time."""
        stamp = parse_time(captured_at).strftime("%Y%m%dT%H%M%SZ")
        return self.window_dir(game_id, window) / f"{stamp}.json"

    def captures(self, game_id: str, window: str) -> List[Path]:
        d = self.window_dir(game_id, window)
        return sorted(d.glob("*.json")) if d.exists() else []

    def ledger_files(self) -> List[Path]:
        files = [self.root / "ledger.jsonl"] if (self.root / "ledger.jsonl").exists() else []
        return files + sorted((self.root / "ledger").glob("*.jsonl")) if (self.root / "ledger").exists() else files

    def events(self) -> List[Dict[str, Any]]:
        rows = []
        for n, f in enumerate(self.ledger_files()):
            rows += [(json.loads(line), n, k) for k, line in enumerate(f.read_text().splitlines()) if line.strip()]
        return [r for r, _, _ in sorted(rows, key=lambda x: (x[0]["at_utc"], x[1], x[2]))]

    def log(self, event: str, **fields: Any) -> Dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        row = {"at_utc": iso(self.clock()), "event": event, **({"run": self.run} if self.run else {}), **fields}
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with open(self.ledger, "a") as f:            # append only
            f.write(canonical(row) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return row

    def write(self, snap: Dict[str, Any]) -> Path:
        if not verify(snap):
            raise ValueError("snapshot hash does not verify")
        if self.captures(snap["game"]["game_id"], snap["window"]):
            raise FileExistsError("window already captured")
        p = self.path(snap["game"]["game_id"], snap["window"], snap["captured_at_utc"])
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)   # raises FileExistsError
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(snap, indent=2, sort_keys=True) + "\n")
        return p

    def known_schedule(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for e in self.events():
            if e["event"] in ("schedule_seen", "schedule_change"):
                out[e["game"]["game_id"]] = e["game"]
        return out


# --------------------------------------------------------------------------- collection run


@dataclass
class Sources:
    schedule: Callable[[], Any]
    roster: Callable[[str], Any]
    injuries: Callable[[], Any]
    schedule_url: str = "espn:scoreboard"
    roster_url: str = "espn:team-roster/{team}"
    injuries_url: str = "espn:injuries"


def collect(store: Store, sources: Sources, *, horizon: timedelta = timedelta(hours=36),
            dry_run_game: Optional[str] = None) -> Dict[str, Any]:
    """One idempotent pass: reconcile the schedule, log missed windows, capture due windows."""
    clock = store.clock
    summary: Dict[str, Any] = {"captured": [], "duplicates": [], "missed": [], "refused": [], "failures": [],
                               "schedule_changes": [], "missing_games": []}
    store.log("run_started")                         # heartbeat: proves the collector was alive at this time
    sched = read("schedule", sources.schedule_url, sources.schedule, clock)
    if not sched.ok:
        summary["failures"].append(store.log("source_failure", source="schedule", provenance=sched.provenance()))
        return summary
    games = {g.game_id: g for g in parse_schedule(sched.payload)}
    now = clock()
    known = store.known_schedule()
    for gid, g in sorted(games.items()):
        prev = known.get(gid)
        if prev is None:
            store.log("schedule_seen", game=g.record())
        elif prev != g.record():
            summary["schedule_changes"].append(store.log("schedule_change", game=g.record(), previous=prev))
    window_lo = min((g.tipoff for g in games.values()), default=now)
    for gid, prev in sorted(known.items()):
        t = parse_time(prev["scheduled_tipoff_utc"])
        if gid not in games and t > now - timedelta(hours=6) and t >= window_lo and prev["state"] == "pre":
            summary["missing_games"].append(store.log("game_missing_from_schedule", game=prev))

    done = {(e["game_id"], e["window"]) for e in store.events() if e["event"] in ("captured", "window_missed")}
    for gid, g in sorted(games.items()):
        if dry_run_game is not None and gid != dry_run_game:
            continue
        for w in WINDOWS:
            if (gid, w) in done or store.captures(gid, w):
                continue
            if now >= g.tipoff:
                summary["missed"].append(store.log("window_missed", game_id=gid, window=w,
                                                   tipoff=iso(g.tipoff), noticed_at=iso(now)))
        due = ["dry_run"] if dry_run_game == gid else [w for w in due_windows(g.tipoff, now)
                                                         if g.tipoff - now <= horizon]
        for w in due:
            if w != "dry_run" and ((gid, w) in done or store.captures(gid, w)):
                if store.captures(gid, w):
                    summary["duplicates"].append(store.log("duplicate_capture_skipped", game_id=gid, window=w))
                continue
            rosters = {t: read(f"roster:{t}", sources.roster_url.format(team=t), lambda t=t: sources.roster(t), clock)
                       for t in (g.home_team_id, g.away_team_id)}
            inj = read("injuries", sources.injuries_url, sources.injuries, clock)
            for f in (inj, *rosters.values()):
                if not f.ok:
                    summary["failures"].append(store.log("source_failure", game_id=gid, window=w,
                                                         source=f.source, provenance=f.provenance()))
            captured = clock()
            try:
                snap = build_snapshot(g, w, captured, sched, rosters, inj, dry_run=(w == "dry_run"), run=store.run)
            except Refused as exc:
                summary["refused"].append(store.log("capture_refused", game_id=gid, window=w, reason=str(exc)))
                continue
            try:
                p = store.write(snap)
            except FileExistsError:
                summary["duplicates"].append(store.log("duplicate_capture_skipped", game_id=gid, window=w))
                continue
            summary["captured"].append(store.log(
                "captured", game_id=gid, window=w, window_status=snap["window_status"],
                captured_at=snap["captured_at_utc"], snapshot_sha256=snap["snapshot_sha256"],
                path=str(p.relative_to(store.root))))
    return summary
