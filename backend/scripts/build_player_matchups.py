"""Publish CourtGeek's opponent-matchup artifacts (FR-05 data, WP-B.1).

    python3 -m backend.scripts.build_player_matchups
    python3 -m backend.scripts.build_player_matchups --dry-run

Writes one file per current NBA franchise, named by its ESPN team id:
`backend/data/courtgeek/player_matchups/<espn_team_id>.json`. Each holds, for
every athlete with at least one played meeting against that opponent, the
newest THREE completed, played observations against it across seasons
`FIRST_SEASON`..current.

**Same discipline as `build_player_history`, and reusing it.** The warehouse is
opened read-only through `ReadOnlySource` (never migrated, never written),
files are written to a temporary path, verified, then renamed. Nothing is
derived: every number is the provider's, carried with its `source_hash`.

**One file per opponent**, because the page that serves FR-05 already knows
the opponent (the game context) and needs one opponent's rows only. A single
file of every pair would be loaded whole for every page. Thirty small files is
also how the deploy packages it: `backend/data/courtgeek/` is committed by the
daily workflow (`git add backend/data/courtgeek/`) and read off disk by Next.

**Which observations count.** Rule for rule the player-history contract:
completed only (`JOIN games`, results-only), DNPs excluded, NULL kept as NULL,
audited retractions excluded. Unconfirmed participation is never stored by the
ingest (`player_ingest._classify` returns "skip"), so it cannot appear here.
Only regular season (2), playoffs (3) and play-in (5) are read; both sides of
the meeting must be one of the thirty franchises, which keeps All-Star and
exhibition opponents out. Ordering is `(date_utc, game_id)` descending.

**Coverage is published beside the rows, never implied by them.** The
warehouse proves which completed games have player observations; what it
cannot know (ESPN 404s, unidentified lines that were never stored) comes from
the committed manifest `backend/data/coverage/player_game_gaps.json`. A
historical season game without observations that the manifest does not
explain refuses publication: an unexplained hole is not something to paper
over with a "no recorded meeting".

**It refuses rather than shrink.** Per pair, `meetings` (all played meetings
in coverage) is cumulative. A pair that disappears, a count that falls, or an
observation that leaves a window that still has room is a loss unless an
audited retraction explains it; any loss leaves every published file as it
was. An existing opponent file is never deleted. When nothing but
`generated_at` would change, the file is not rewritten at all.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from backend.scripts.build_player_history import (
    ReadOnlySource,
    SourceUnreadable,
    retracted_observations,
)
from backend.services.espn.client import current_season

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
logger = logging.getLogger("build_player_matchups")

ROOT = Path(__file__).resolve().parent.parent.parent
OUT_DIR = ROOT / "backend" / "data" / "courtgeek" / "player_matchups"
MANIFEST = ROOT / "backend" / "data" / "coverage" / "player_game_gaps.json"

#: The artifact's own contract version (not the warehouse's).
ARTIFACT_SCHEMA_VERSION = 1
#: Meetings served per pair.
WINDOW = 3
#: First season of the verified historical backfill (WP-A).
FIRST_SEASON = 2025
#: Regular season, playoffs, play-in. Preseason (1) and All-Star (4) are not
#: meetings between franchises.
SEASON_TYPES: Tuple[int, ...] = (2, 3, 5)
#: The thirty current franchises, by ESPN team id. Each must resolve to a
#: `teams` row; the warehouse also holds All-Star and exhibition teams.
FRANCHISE_ESPN_IDS: Tuple[str, ...] = tuple(str(i) for i in range(1, 31))
#: Each observation is published as a positional array in this order; the
#: artifact carries the list as `observation_fields`, so it stays
#: self-describing while ~40% smaller than repeating keys 40,000 times.
OBSERVATION_FIELDS: Tuple[str, ...] = (
    "game_id", "date_utc", "season", "season_type", "team_espn_id",
    "minutes", "pts", "reb", "ast", "source_hash",
)


def observation_dicts(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A published entry's observations as `{field: value}` dicts."""
    return [dict(zip(OBSERVATION_FIELDS, row)) for row in entry.get("observations") or []]


class PublicationRefused(RuntimeError):
    """The run would publish something less trustworthy than what is live."""


# ------------------------------------------------------------------ inputs


def load_manifest(path: Path = MANIFEST) -> Dict[str, Any]:
    try:
        manifest = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceUnreadable(f"coverage manifest {path} unreadable: {exc}") from exc
    for key in ("unavailable_games", "identity_omissions"):
        if not isinstance(manifest.get(key), list):
            raise SourceUnreadable(f"coverage manifest {path} has no {key} list")
    return manifest


def franchises(conn: sqlite3.Connection, espn_ids: Sequence[str]) -> Dict[int, Dict[str, Any]]:
    """`{internal team_id: identity}` for each franchise; every one must exist."""
    found: Dict[int, Dict[str, Any]] = {}
    missing = []
    for espn_id in espn_ids:
        row = conn.execute(
            "SELECT team_id, espn_id, display_name, abbreviation FROM teams WHERE espn_id = ?",
            (espn_id,),
        ).fetchone()
        if row is None:
            missing.append(espn_id)
            continue
        found[int(row[0])] = {
            "espn_id": str(row[1]), "name": row[2], "abbreviation": row[3]}
    if missing:
        raise SourceUnreadable(f"no teams row for franchise ESPN ids {missing}")
    return found


_OBSERVATIONS = """
SELECT p.provider, p.athlete_id, a.display_name, p.game_id, p.date_utc,
       p.season, p.season_type, p.team_id, p.opponent_team_id,
       p.minutes, p.pts, p.reb, p.ast, p.source_hash, p.source
  FROM courtgeek_player_games p
  JOIN games g ON g.game_id = p.game_id
  JOIN courtgeek_athletes a ON a.provider = p.provider AND a.athlete_id = p.athlete_id
 WHERE p.did_not_play = 0 AND p.season BETWEEN ? AND ?
   AND p.season_type IN ({types})
 ORDER BY p.opponent_team_id, p.provider, p.athlete_id, p.date_utc DESC, p.game_id DESC
"""


def _num(value: Any) -> Optional[float]:
    return None if value is None else float(value)


# ---------------------------------------------------------------- coverage


def _season_games(conn, first: int, last: int, fr: Dict[int, Dict[str, Any]]):
    """Completed franchise-vs-franchise games, and which have observations."""
    types = ",".join("?" * len(SEASON_TYPES))
    rows = conn.execute(
        f"SELECT g.game_id, g.season, g.season_type, g.date_utc, g.home_team_id, "
        f"g.away_team_id, EXISTS (SELECT 1 FROM courtgeek_player_games p "
        f"WHERE p.game_id = g.game_id) FROM games g "
        f"WHERE g.season BETWEEN ? AND ? AND g.season_type IN ({types})",
        (first, last, *SEASON_TYPES),
    ).fetchall()
    return [r for r in rows if r[4] in fr and r[5] in fr]


def coverage(conn, first: int, last: int, current: int,
             fr: Dict[int, Dict[str, Any]], manifest: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """Per-opponent coverage blocks, keyed by internal team id.

    Raises when a game in a finished season lacks observations and the
    manifest does not say why.
    """
    unavailable = {g["game_id"]: g for g in manifest["unavailable_games"]}
    omissions = {g["game_id"]: g for g in manifest["identity_omissions"]}
    games = _season_games(conn, first, last, fr)
    by_id = {r[0]: r for r in games}

    unexplained = sorted(
        r[0] for r in games if not r[6] and r[1] < current and r[0] not in unavailable)
    if unexplained:
        raise PublicationRefused(
            f"{len(unexplained)} completed games in finished seasons have no player "
            f"observations and are not in {MANIFEST.name}: {unexplained[:10]}")
    stale = sorted(g for g in unavailable if g in by_id and by_id[g][6])
    if stale:
        raise PublicationRefused(
            f"manifest lists games as unavailable that now have observations: {stale}")

    unknown = sorted(g for g in (*unavailable, *omissions) if g not in by_id)
    if unknown:
        raise PublicationRefused(f"manifest names games not in the warehouse: {unknown}")

    blocks: Dict[int, Dict[str, Any]] = {}
    for team_id in fr:
        seasons: Dict[str, Any] = {}
        for s in range(first, last + 1):
            seasons[str(s)] = {
                "in_progress": s >= current,
                "season_types": {},
            }
        blocks[team_id] = {
            "seasons": seasons, "unavailable_games": [], "identity_omissions": [],
            "pending_games": []}

    for gid, season, stype, date, home, away, observed in games:
        for team_id, other in ((home, away), (away, home)):
            st = blocks[team_id]["seasons"][str(season)]["season_types"].setdefault(
                str(stype), {"completed_games": 0, "games_with_observations": 0})
            st["completed_games"] += 1
            st["games_with_observations"] += int(bool(observed))
            if observed:
                continue
            entry = {"game_id": gid, "date_utc": date, "season": season,
                     "season_type": stype, "other_team_espn_id": fr[other]["espn_id"]}
            if gid in unavailable:
                entry["reason"] = unavailable[gid]["reason"]
                blocks[team_id]["unavailable_games"].append(entry)
            else:  # current season, not yet ingested
                blocks[team_id]["pending_games"].append(entry)

    espn_to_internal = {v["espn_id"]: k for k, v in fr.items()}
    for gid, om in omissions.items():
        row = by_id[gid]
        omitted_team = espn_to_internal.get(str(om["team_espn_id"]))
        if omitted_team not in (row[4], row[5]):
            raise PublicationRefused(
                f"manifest: team {om['team_espn_id']} did not play in game {gid}")
        # The omitted player's OPPONENT is the file whose pairs are affected.
        for faced in (row[4], row[5]):
            if faced == omitted_team:
                continue
            blocks[faced]["identity_omissions"].append({
                "game_id": gid, "date_utc": row[3], "season": row[1],
                "season_type": row[2], "omitted_line_team_espn_id": str(om["team_espn_id"]),
                "reason": om["reason"]})

    for block in blocks.values():
        for key in ("unavailable_games", "identity_omissions", "pending_games"):
            block[key].sort(key=lambda e: (e["date_utc"], e["game_id"]), reverse=True)
        block["athlete_level_complete"] = False
        block["absence_means"] = (
            "no played meeting recorded within the covered seasons; not proof "
            "that the player never faced this opponent")
    return blocks


# ------------------------------------------------------------------- build


def build(
    source,
    *,
    season: int,
    manifest: Dict[str, Any],
    generated_at: Optional[str] = None,
    first_season: int = FIRST_SEASON,
    franchise_ids: Sequence[str] = FRANCHISE_ESPN_IDS,
    window: int = WINDOW,
) -> Dict[str, Dict[str, Any]]:
    """`{espn_team_id: payload}` for every franchise. Pure given the inputs."""
    conn = source.conn
    fr = franchises(conn, franchise_ids)
    retracted = retracted_observations(source)
    blocks = coverage(conn, first_season, season, season, fr, manifest)
    generated_at = generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")

    players: Dict[int, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    sources: Dict[int, Set[str]] = defaultdict(set)
    types = ",".join("?" * len(SEASON_TYPES))
    rows = conn.execute(_OBSERVATIONS.format(types=types),
                        (first_season, season, *SEASON_TYPES))
    for (provider, athlete, name, gid, date, s, stype, team, opp,
         minutes, pts, reb, ast, source_hash, row_source) in rows:
        if opp not in fr or team not in fr:
            continue
        if team == opp:
            raise PublicationRefused(f"game {gid} athlete {athlete}: team equals opponent")
        key = f"{provider}:{athlete}"
        if (key, gid) in retracted:
            continue
        entry = players[opp].setdefault(key, {"name": name, "meetings": 0, "observations": []})
        entry["meetings"] += 1
        sources[opp].add(row_source)
        if len(entry["observations"]) < window:
            entry["observations"].append([
                gid, date, int(s), int(stype), fr[team]["espn_id"],
                _num(minutes), _num(pts), _num(reb), _num(ast), source_hash])

    seasons = list(range(first_season, season + 1))
    out: Dict[str, Dict[str, Any]] = {}
    for team_id, identity in fr.items():
        entries = dict(sorted(players.get(team_id, {}).items()))
        out[identity["espn_id"]] = {
            "schema_version": ARTIFACT_SCHEMA_VERSION,
            "basis": "observed",
            "source": "espn",
            # The warehouse's own provenance for every counted row.
            "observation_sources": sorted(sources.get(team_id, ())),
            "generated_at": generated_at,
            "opponent": identity,
            "seasons": seasons,
            "current_season": season,
            "window_max": window,
            "order": "date_utc desc, game_id desc",
            "observation_fields": list(OBSERVATION_FIELDS),
            "coverage": blocks[team_id],
            "pairs": len(entries),
            "observations": sum(len(e["observations"]) for e in entries.values()),
            "meetings": sum(e["meetings"] for e in entries.values()),
            "players": entries,
        }
    return out


# ---------------------------------------------------------------- validate


def validate(payload: Dict[str, Any]) -> None:
    """Structural check of one payload; raises on anything malformed."""
    def bad(msg: str):
        raise PublicationRefused(f"opponent {payload.get('opponent', {}).get('espn_id')}: {msg}")

    for key in ("schema_version", "basis", "source", "generated_at", "opponent",
                "seasons", "coverage", "pairs", "observations", "meetings", "players"):
        if key not in payload:
            bad(f"missing {key}")
    if payload["basis"] != "observed" or payload["source"] != "espn":
        bad("basis/source wrong")
    if payload.get("observation_fields") != list(OBSERVATION_FIELDS):
        bad("observation_fields differ from the contract")
    players = payload["players"]
    sources = payload.get("observation_sources")
    if not isinstance(sources, list) or bool(sources) != bool(players) or not all(
            isinstance(s, str) and s.startswith("espn:") for s in sources):
        bad("observation_sources must name the ESPN source of every counted row")
    if payload["pairs"] != len(players):
        bad("pair count mismatch")
    total = meetings = 0
    for key, entry in players.items():
        if any(len(row) != len(OBSERVATION_FIELDS) for row in entry["observations"]):
            bad(f"{key}: malformed observation row")
        obs = observation_dicts(entry)
        if not 1 <= len(obs) <= payload["window_max"]:
            bad(f"{key}: {len(obs)} observations")
        if entry["meetings"] < len(obs):
            bad(f"{key}: meetings below observations")
        order = [(o["date_utc"], o["game_id"]) for o in obs]
        if order != sorted(order, reverse=True) or len(set(order)) != len(order):
            bad(f"{key}: observations out of order or duplicated")
        for o in obs:
            if not (isinstance(o["game_id"], str) and isinstance(o["date_utc"], str)
                    and isinstance(o["team_espn_id"], str)
                    and isinstance(o["source_hash"], str) and o["source_hash"]
                    and type(o["season"]) is int and type(o["season_type"]) is int):
                bad(f"{key}: wrong identity or provenance type in {o['game_id']}")
            if o["season"] not in payload["seasons"] or o["season_type"] not in SEASON_TYPES:
                bad(f"{key}: season or season type out of contract in {o['game_id']}")
            if not all(o[f] is None or type(o[f]) is float
                       for f in ("minutes", "pts", "reb", "ast")):
                bad(f"{key}: statistic neither a number nor null in {o['game_id']}")
            if o["team_espn_id"] == payload["opponent"]["espn_id"]:
                bad(f"{key}: team equals opponent in {o['game_id']}")
        total += len(obs)
        meetings += entry["meetings"]
    if total != payload["observations"] or meetings != payload["meetings"]:
        bad("observation totals mismatch")


def _semantic(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in payload.items() if k != "generated_at"}


def losses(previous: Dict[str, Any], payload: Dict[str, Any],
           retracted: Set[Tuple[str, str]]) -> List[str]:
    """Unexplained losses relative to the published file.

    A window that is full may rotate (older game replaced by a newer one).
    Anything else that disappears must be an audited retraction.
    """
    lost: List[str] = []
    new_players = payload["players"]
    for key, old in (previous.get("players") or {}).items():
        new = new_players.get(key)
        old_obs = observation_dicts(old)
        old_ids = [o["game_id"] for o in old_obs]
        retracted_here = sum((key, g) in retracted for g in old_ids)
        if new is None:
            if retracted_here < len(old_ids) or old.get("meetings", 0) > retracted_here:
                lost.append(f"{key}: pair absent")
            continue
        if new["meetings"] < old.get("meetings", 0) - retracted_here:
            lost.append(f"{key}: meetings {old.get('meetings')} -> {new['meetings']}")
        new_obs = observation_dicts(new)
        kept = {o["game_id"] for o in new_obs}
        full = len(new_obs) >= payload["window_max"]
        oldest = (new_obs[-1]["date_utc"], new_obs[-1]["game_id"]) if new_obs else None
        for o in old_obs:
            if o["game_id"] in kept or (key, o["game_id"]) in retracted:
                continue
            if full and (o["date_utc"], o["game_id"]) < oldest:
                continue  # legitimate rotation
            lost.append(f"{key}: game {o['game_id']} left a window with room")
    return lost


# ----------------------------------------------------------------- publish


def _read(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def publish(out_dir: Path, payloads: Dict[str, Dict[str, Any]],
            retracted: Set[Tuple[str, str]], *, dry_run: bool = False,
            allow_shrink: bool = False) -> Dict[str, int]:
    """Validate everything, then write only what changed. All or nothing up
    to the renames: no file is replaced unless every payload passed."""
    out_dir = Path(out_dir)
    plan: List[Tuple[Path, Dict[str, Any]]] = []
    refusals: List[str] = []
    unchanged = 0
    for espn_id, payload in sorted(payloads.items(), key=lambda kv: int(kv[0])):
        validate(payload)
        path = out_dir / f"{espn_id}.json"
        previous = _read(path)
        if previous is not None:
            if _semantic(previous) == _semantic(payload):
                unchanged += 1
                continue
            lost = losses(previous, payload, retracted)
            if lost and not allow_shrink:
                refusals.append(f"{espn_id}: " + "; ".join(lost[:5]))
                continue
        plan.append((path, payload))
    if out_dir.exists():
        extra = sorted(p.name for p in out_dir.glob("*.json") if p.stem not in payloads)
        if extra:
            logger.warning("leaving files this run did not build in place: %s", extra)
    if refusals:
        raise PublicationRefused("unexplained loss of observations: " + " | ".join(refusals))
    if dry_run:
        return {"written": 0, "would_write": len(plan), "unchanged": unchanged}

    out_dir.mkdir(parents=True, exist_ok=True)
    temps: List[Tuple[Path, Path]] = []
    try:
        for path, payload in plan:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=False))
            if _read(tmp) != payload:
                raise PublicationRefused(f"{tmp} does not read back as built")
            temps.append((tmp, path))
        for tmp, path in temps:
            tmp.replace(path)
    finally:
        for tmp, _ in temps:
            tmp.unlink(missing_ok=True)
    return {"written": len(plan), "unchanged": unchanged}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--warehouse", default=None,
                        help="path to the warehouse (default: HARDWOOD_WAREHOUSE / standard path)")
    parser.add_argument("--season", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-shrink", action="store_true")
    args = parser.parse_args(argv)
    season = args.season or current_season()

    try:
        manifest = load_manifest(Path(args.manifest))
        source = ReadOnlySource.open(Path(args.warehouse) if args.warehouse else None)
    except SourceUnreadable as exc:
        logger.error("%s", exc)
        return 1
    try:
        payloads = build(source, season=season, manifest=manifest)
        retracted = retracted_observations(source)
    except (SourceUnreadable, PublicationRefused, sqlite3.OperationalError) as exc:
        logger.error("nothing published: %s", exc)
        return 1
    finally:
        source.close()

    pairs = sum(p["pairs"] for p in payloads.values())
    obs = sum(p["observations"] for p in payloads.values())
    logger.info("seasons %d-%d: %d opponents, %d pairs, %d observations",
                FIRST_SEASON, season, len(payloads), pairs, obs)
    if not pairs:
        logger.error("no player-opponent observations; nothing published")
        return 1
    try:
        result = publish(Path(args.out_dir), payloads, retracted,
                         dry_run=args.dry_run, allow_shrink=args.allow_shrink)
    except (PublicationRefused, OSError) as exc:
        logger.error("nothing published, previous files left in place: %s", exc)
        return 1
    logger.info("%s", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
