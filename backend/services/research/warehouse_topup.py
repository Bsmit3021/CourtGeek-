"""Step 8D.3D: read-only warehouse freshness top-up on a temporary copy. RESEARCH_ONLY, dry-run.

The production / research warehouse is never written. It is opened read-only
to verify its SHA-256 and integrity, then byte-copied to a temporary file. Only
that copy is extended, one missing completed game at a time, with the project's
own ingestion code:

  games row     ESPNLoader.load_events(scoreboard event)        (as build_warehouse)
  player rows   parse_box_score + ingest_box_score + reconcile   (as backfill_player_logs)

Each game is first applied to a throwaway *stage* copy, and the stage is validated
with the full integrity validator (run_checks + run_player_checks: duplicates,
orphans, team-game reconciliation, zero-minute manifest, DNP evidence) plus
foreign keys, identities and leakage. Only a stage that passes replaces the temp
copy; anything uncertain is QUARANTINED with reasons and the temp copy is left
exactly as it was. Nothing is inferred or invented: a game whose box score is
not final, not reconcilable, or partially present is not used.

Odds fields are stripped from scoreboard events before loading (no sportsbook inputs).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.services.data import player_features as pf
from backend.services.data.espn_loader import ESPNLoader
from backend.services.data.player_box import BoxScoreError, parse_box_score
from backend.services.data.player_ingest import ingest_box_score
from backend.services.data.warehouse import Warehouse
from backend.services.research import pregame_snapshots as snaps

VERSION = "warehouse-topup-8d3d.1"
LABEL = "RESEARCH_ONLY"
FRANCHISE_SEASON_TYPES = (2, 3, 5)
ODDS_KEYS = ("odds", "pickcenter", "againstTheSpread")


class TopupRefused(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plain(value: Any) -> Any:
    """`value` as plain JSON, converting dataclasses on the way.

    `validate` returns `team_game_findings` as `TeamGameFinding` dataclasses, and the top-up
    record is sealed by canonicalising it with `json.dumps`. Embedding the objects raised
    TypeError from inside `topup`, after the top-up and its validation had already succeeded, so
    a topped-up warehouse carrying any team-game finding could not be sealed at all and the whole
    pregame path died on it. They are converted here, never dropped: the findings are the evidence
    the record exists to carry.

    The conversion happens only at this serialising boundary. `validate` keeps handing the
    dataclasses themselves to its in-process consumers, because `forecast_quarantine` reads them
    by attribute (`_failing_triples`) -- turn them into dicts there and the quarantine silently
    finds nothing to quarantine. The same reasoning is written out in
    `backend/scripts/research_warehouse_publish.py`, which plainifies for its manifest alone.

    No sealed hash moves: a record that held a finding could not be hashed before, and for one
    that held none this is the identity.
    """
    if is_dataclass(value) and not isinstance(value, type):
        return plain(asdict(value))
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


def payload_sha(payload: Any) -> str:
    return hashlib.sha256(json.dumps(plain(payload), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass
class Fetched:
    payload: Any
    retrieved_at: str          # ISO UTC, when the source was read (fixture: as recorded)


@dataclass
class Validator:
    """The project's validator, injected so tests and CLI share one implementation."""
    open_read_only: Callable[[Path], Any]
    run_checks: Callable[[Any], List[Any]]
    run_player_checks: Callable[..., Tuple[List[Any], List[Any]]]
    manifest: Dict[str, Any]


# --------------------------------------------------------------------------- validation


def validate(path: Path, v: Validator, *, added: Sequence[str] = (), cutoff: Optional[datetime] = None,
             target_game: Optional[str] = None) -> Dict[str, Any]:
    w = v.open_read_only(path)
    conn = w.conn
    try:
        checks = v.run_checks(w)
        pchecks, team_game_findings = v.run_player_checks(w, manifest=v.manifest)
        failed = [f"{c.name}: {c.detail}" for c in [*checks, *pchecks] if not c.passed]
        fk = [tuple(r) for r in conn.execute("PRAGMA foreign_key_check")]
        dup_games = [tuple(r) for r in conn.execute("SELECT game_id, COUNT(*) FROM games GROUP BY 1 HAVING COUNT(*) > 1")]
        dup_rows = [tuple(r) for r in conn.execute(
            "SELECT provider, athlete_id, game_id, COUNT(*) FROM courtgeek_player_games GROUP BY 1,2,3 HAVING COUNT(*) > 1")]
        identity, leakage, new_zero = [], [], []
        for gid in added:
            g = conn.execute("SELECT home_team_id, away_team_id, date_utc FROM games WHERE game_id = ?", (gid,)).fetchone()
            if g is None:
                identity.append(f"{gid}: no games row")
                continue
            sides = {int(g[0]), int(g[1])}
            for team, opp in conn.execute("SELECT DISTINCT team_id, opponent_team_id FROM courtgeek_player_games "
                                          "WHERE game_id = ?", (gid,)):
                if int(team) not in sides or (opp is not None and {int(team), int(opp)} != sides):
                    identity.append(f"{gid}: row team {team} / opponent {opp} not the game's sides {sorted(sides)}")
            if cutoff is not None and pf.parse_time(g[2]) + pf.POSTGAME_LAG > cutoff:
                leakage.append(f"{gid}: starts {g[2]}, inside the 4 h lag before cutoff {snaps.iso(cutoff)}")
            if gid == target_game:
                leakage.append(f"{gid}: is the target game")
        verified = {tuple(x.split(":")[:2]) for x in v.manifest.get("verified_zero_minute_appearances") or []}
        new_zero = [f"{g}:{a}" for g, a in conn.execute(
            f"SELECT game_id, athlete_id FROM courtgeek_player_games WHERE did_not_play = 0 AND minutes = 0 "
            f"AND game_id IN ({','.join('?' * len(added))})", list(added)) if (str(g), str(a)) not in verified] if added else []
    finally:
        conn.close()
    out = {"integrity_failures": failed, "new_unverified_zero_minute": new_zero, "foreign_key_violations": fk[:10], "duplicate_games": dup_games[:10],
           "duplicate_player_rows": dup_rows[:10], "identity_problems": identity, "leakage": leakage}
    out["ok"] = not any(out[k] for k in out)
    #: Added after `ok` is decided, so it can never change the verdict. The forecasting quarantine
    #: (services/research/forecast_quarantine.py) derives itself from these, rather than from a list
    #: anyone could edit; the validator's own judgement stays the only source.
    out["team_game_findings"] = list(team_game_findings)
    return out


# --------------------------------------------------------------------------- planning


def team_map(conn) -> Dict[str, int]:
    rows = [(str(r[0]), int(r[1])) for r in conn.execute(
        "SELECT espn_id, team_id FROM teams WHERE conference IS NOT NULL AND espn_id IS NOT NULL")]
    m = dict(rows)
    if len(m) != len(rows) or len(set(m.values())) != len(m):
        raise TopupRefused("ESPN -> warehouse team map is not one-to-one")
    return m


def required_games(schedules: Dict[str, Optional[List[Dict[str, Any]]]], cutoff: datetime,
                   target_game: str) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Completed franchise games of the involved teams usable before cutoff - lag (target and future excluded)."""
    usable_until = cutoff - pf.POSTGAME_LAG
    need: Dict[str, Dict[str, Any]] = {}
    unsettled = []
    for team, sched in sorted(schedules.items()):
        if sched is None:          # nothing can be planned for this team; the inference gate abstains it ("unknown")
            unsettled.append({"game_id": None, "team": team, "state": "schedule_unavailable"})
            continue
        for g in sched:
            if g["game_id"] == target_game or g["start"] > usable_until or g["season_type"] not in FRANCHISE_SEASON_TYPES:
                continue
            if any(x in g["status_name"].upper() for x in ("POSTPONED", "CANCELED", "CANCELLED")):
                continue
            if g["state"] != "post":
                unsettled.append({"game_id": g["game_id"], "team": team, "state": g["state"]})
                continue
            need[g["game_id"]] = g
    return need, unsettled


def classify(conn, need: Dict[str, Dict[str, Any]], espn_to_wh: Dict[str, int]) -> Dict[str, Dict[str, Any]]:
    """present | absent (top-up) | games_row_only (top-up player rows) | partial (quarantine) | unmapped."""
    out = {}
    for gid, g in sorted(need.items()):
        teams = [espn_to_wh.get(t) for t in g["teams"]]
        if None in teams:
            out[gid] = {"state": "unmapped", "teams": g["teams"]}
            continue
        row = conn.execute("SELECT home_team_id, away_team_id FROM games WHERE game_id = ?", (gid,)).fetchone()
        have = {int(r[0]) for r in conn.execute(
            "SELECT DISTINCT team_id FROM courtgeek_player_games WHERE game_id = ? AND provider = 'espn'", (gid,))}
        if row is not None and {int(row[0]), int(row[1])} != set(teams):
            out[gid] = {"state": "team_mismatch", "warehouse": [int(row[0]), int(row[1])], "schedule": teams}
        elif row is not None and have == set(teams):
            out[gid] = {"state": "present"}
        elif row is None and not have:
            out[gid] = {"state": "absent"}
        elif row is not None and not have:
            out[gid] = {"state": "games_row_only"}
        else:
            out[gid] = {"state": "partial", "teams_with_rows": sorted(have)}
    return out


# --------------------------------------------------------------------------- ingestion of one game


def _strip_odds(event: Dict[str, Any]) -> Dict[str, Any]:
    e = json.loads(json.dumps(event))
    for k in ODDS_KEYS:
        e.pop(k, None)
    for c in e.get("competitions") or []:
        for k in ODDS_KEYS:
            c.pop(k, None)
    return e


def _games_row(conn, gid: str) -> Optional[Tuple]:
    r = conn.execute("SELECT date_utc, home_team_id, away_team_id, home_score, away_score FROM games WHERE game_id = ?",
                     (gid,)).fetchone()
    return None if r is None else tuple(r)


def apply_game(stage: Path, gid: str, event: Optional[Fetched], summary: Fetched, cutoff: datetime,
               target_game: str, espn_to_wh: Dict[str, int]) -> Dict[str, Any]:
    """Load one completed game into `stage` with the project's own loaders. Raises TopupRefused on doubt."""
    if gid == target_game:
        raise TopupRefused("target game")
    w = Warehouse(stage)
    try:
        before = _games_row(w.conn, gid)
        if event is not None:
            ev = _strip_odds(event.payload)
            if str(ev.get("id")) != gid:
                raise TopupRefused(f"scoreboard event is for {ev.get('id')}")
            sides = {str((c.get("team") or {}).get("id")) for c in (ev.get("competitions") or [{}])[0].get("competitors") or []}
            if not sides <= set(espn_to_wh):
                raise TopupRefused(f"event teams {sorted(sides)} not in the ESPN team map")
            loader = ESPNLoader(w)
            game_row, _ = loader.parse_event(ev)
            if game_row is None:
                raise TopupRefused("scoreboard event is not a final result")
            if pf.parse_time(game_row.date_utc) + pf.POSTGAME_LAG > cutoff:
                raise TopupRefused("game is inside the 4 h post-game lag before the cutoff")
            if before is None:
                loader.load_events([ev])
                with w.transaction() as c:      # source retrieval time, not the wall clock
                    c.execute("UPDATE games SET fetched_at = ? WHERE game_id = ?", (event.retrieved_at, gid))
            else:
                new = (game_row.date_utc, game_row.home_team_id, game_row.away_team_id, game_row.home_score,
                       game_row.away_score)
                if tuple(before) != new:
                    raise TopupRefused(f"source data changed for an existing games row: {before} -> {new}")
        elif before is None:
            raise TopupRefused("no games row and no scoreboard event")
        try:
            parsed = parse_box_score(summary.payload)
        except BoxScoreError as exc:
            raise TopupRefused(f"summary parse: {exc}")
        if parsed.game_id != gid:
            raise TopupRefused(f"summary is for game {parsed.game_id}")
        if not parsed.is_final:
            raise TopupRefused("summary is not final")
        try:
            result = ingest_box_score(w, parsed, fetched_at=summary.retrieved_at, observed_at=summary.retrieved_at)
        except Exception as exc:  # IngestError and friends: identity or evidence the writer refused
            raise TopupRefused(f"ingest: {exc}")
        if result.reason:
            raise TopupRefused(f"ingest: {result.reason}")
        if result.updated:
            raise TopupRefused("ingest would update existing verified rows")
        if not result.inserted:
            raise TopupRefused("nothing new: this game's player rows are already stored")
        expected = len(parsed.lines) - len(result.coverage_gaps)
        stored = w.conn.execute("SELECT COUNT(*) FROM courtgeek_player_games WHERE game_id = ?", (gid,)).fetchone()[0]
        if stored != expected:
            raise TopupRefused(f"reconciliation: payload carried {expected} storable lines, copy holds {stored}")
        return {"game_id": gid, "games_row_added": before is None, "player_rows_added": result.inserted,
                "coverage_gaps": len(result.coverage_gaps), "identity_omissions": result.identity_omissions}
    finally:
        w.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        w.close()


# --------------------------------------------------------------------------- top-up


@dataclass
class TopupResult:
    record: Dict[str, Any]
    temp_path: Optional[Path]


def topup(base: Path, work: Path, *, expected_base_sha: Optional[str], schedules, cutoff: datetime, target_game: str,
          fetch_event: Callable[[str], Optional[Fetched]], fetch_summary: Callable[[str], Optional[Fetched]],
          v: Validator) -> TopupResult:
    """Verify base, plan, apply each missing game through a validated stage, validate the whole copy."""
    base = Path(base).resolve()
    base_sha = sha256_file(base)
    if expected_base_sha and base_sha != expected_base_sha:
        raise TopupRefused(f"base warehouse {base_sha} is not the verified snapshot {expected_base_sha}")
    base_val = validate(base, v)
    if not base_val["ok"]:
        raise TopupRefused(f"base warehouse fails validation: {base_val}")
    ro = v.open_read_only(base)
    try:
        espn_to_wh = team_map(ro.conn)
        need, unsettled = required_games(schedules, cutoff, target_game)
        plan = classify(ro.conn, need, espn_to_wh)
    finally:
        ro.conn.close()
    todo = [g for g, x in plan.items() if x["state"] in ("absent", "games_row_only")]
    plan_digest = payload_sha({"base": base_sha, "cutoff": snaps.iso(cutoff), "target": target_game, "todo": todo})
    work.mkdir(parents=True, exist_ok=True)
    temp = work / f"topup-{base_sha[:12]}-{plan_digest[:12]}.sqlite"
    if temp.exists():
        os.chmod(temp, 0o644)
        temp.unlink()                         # a temp copy is rebuilt, never trusted from a previous run
    shutil.copyfile(base, temp)
    added, quarantined, sources = [], [], {}
    for gid in todo:
        ev = fetch_event(gid) if plan[gid]["state"] == "absent" else None
        sm = fetch_summary(gid)
        sources[gid] = {"scoreboard_event": None if ev is None else {"sha256": payload_sha(ev.payload), "retrieved_at": ev.retrieved_at},
                        "summary": None if sm is None else {"sha256": payload_sha(sm.payload), "retrieved_at": sm.retrieved_at}}
        if sm is None or (plan[gid]["state"] == "absent" and ev is None):
            quarantined.append({"game_id": gid, "reason": "source unavailable"})
            continue
        stage = work / f"stage-{gid}.sqlite"
        shutil.copyfile(temp, stage)
        try:
            info = apply_game(stage, gid, ev, sm, cutoff, target_game, espn_to_wh)
            val = validate(stage, v, added=[gid], cutoff=cutoff, target_game=target_game)
            if not val["ok"]:
                raise TopupRefused(f"stage validation failed: {val}")
        except TopupRefused as exc:
            quarantined.append({"game_id": gid, "reason": str(exc)})
            for suffix in ("", "-wal", "-shm"):
                Path(f"{stage}{suffix}").unlink(missing_ok=True)
            continue
        for suffix in ("-wal", "-shm"):
            Path(f"{stage}{suffix}").unlink(missing_ok=True)
        os.replace(stage, temp)
        added.append(info)
    added_ids = [a["game_id"] for a in added]
    final = validate(temp, v, added=added_ids, cutoff=cutoff, target_game=target_game)
    for suffix in ("-wal", "-shm"):
        Path(f"{temp}{suffix}").unlink(missing_ok=True)
    os.chmod(temp, 0o444)
    record = {
        "label": LABEL, "version": VERSION, "base_warehouse_sha256": base_sha,
        "temp_warehouse_sha256": sha256_file(temp), "temp_warehouse": temp.name,
        "feature_cutoff_utc": snaps.iso(cutoff), "history_usable_until_utc": snaps.iso(cutoff - pf.POSTGAME_LAG),
        "target_game": target_game, "plan": plan, "unsettled_games": unsettled,
        "added_games": added, "games_added": len(added), "player_rows_added": sum(a["player_rows_added"] for a in added),
        "quarantined": quarantined, "sources": sources,
        # plain JSON: both blocks carry `team_game_findings` dataclasses (see `plain`).
        "base_validation": plain(base_val), "final_validation": plain(final),
        "base_unchanged": sha256_file(base) == base_sha,
        "note": "runtime warehouse SHA is recorded separately from the frozen model training-artifact hashes",
    }
    record["record_sha256"] = payload_sha(record)
    if not final["ok"] or not record["base_unchanged"]:
        return TopupResult(record, None)
    return TopupResult(record, temp)
