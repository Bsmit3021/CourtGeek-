"""Publish the CourtGeek player-history artifact the frontend reads.

    python3 -m backend.scripts.build_player_history
    python3 -m backend.scripts.build_player_history --dry-run

Writes `backend/data/courtgeek/player_history.json`.

**Why an artifact and not a query.** The warehouse is a gitignored SQLite
file republished as a release asset; `.gitignore:1-3` and `backend/main.py`
both say so, and Next.js reads its data off disk at build time — the site is
static and does not depend on the FastAPI process being up. So a page cannot
query SQLite in production, and the only path that works there is the one
every other surface already uses: Python writes JSON, the frontend reads it.
This script is the player equivalent of `build_history`, and nothing new.

**The artifact is bounded by the contract it serves.** Only the last
`--window` (default 20) played observations per athlete are published,
because the read contract serves nothing wider. That matters: an unbounded
per-season dump is ~13 MB growing daily, and D-1 §4 Option B records why
committing that churn is disqualifying. Capped at twenty, the file is at most
`athletes x 20` rows and stops growing once every player has played twenty
games. A player with fewer publishes fewer; nothing is padded. Each entry
still reports `completed_observations` and `dnp_games` over the whole
*season*, so a truncated window says so instead of looking like a complete
record.

**One season, the current one.** Every window, count and athlete is scoped to
`current_season()` — ESPN's end-year number with the July rollover the daily
ingest uses — so backfilling earlier seasons for other surfaces cannot leak
last season's games into a window. Before the new season's first completed game
the athletes of the previous season are published with EMPTY current-season
histories: an honest "no completed games yet", rather than a failed run or
last season's games presented as recent.

**Observed, never predicted.** `basis: "observed"` rides on the artifact and
on every entry. These are provider statistics with the provider's own
`source`, `source_hash` and `observed_at`; no forecast artifact is read here
and no number in this file was produced by a model.

**It refuses rather than publishing something nobody can trust.** An empty
result, a source older than schema v4, a source that covers fewer athletes or
observations than the artifact already published, and an artifact that will
not read back as what was built are all exit 1 with the previous file left
exactly where it was. The write itself goes through a rename, so a reader
sees the whole old artifact or the whole new one and never half of either.

**It opens the warehouse read-only and never migrates it.** `get_warehouse()`
upgrades the schema on open, so publishing through it wrote to the caller's
database as a side effect — a `--dry-run` took the local warehouse from v3 to
v6 and broke a migration test that read that file. A reader has no business
changing its source, so `ReadOnlySource` opens with SQLite's `mode=ro` and a
database too old to serve the read is reported rather than upgraded.

The model boundary does not move. This script reads the CourtGeek tables; it
is not under `services/{prediction,ratings,simulation,playoffs,forecast}`,
and `test_courtgeek_schema.py::TestModelIsolation` still holds.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from backend.services.data.player_history import (
    MAX_WINDOW,
    iter_observed_athletes,
    read_player_history,
)
from backend.services.data.player_ingest import RETRACTED_PREFIX
from backend.services.data.warehouse import SCHEMA_VERSION, WAREHOUSE_PATH
from backend.services.espn.client import current_season

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
logger = logging.getLogger("build_player_history")

ROOT = Path(__file__).resolve().parent.parent.parent
OUT_DIR = ROOT / "backend" / "data" / "courtgeek"
FILENAME = "player_history.json"

#: The schema version that introduced `courtgeek_athletes` and
#: `courtgeek_player_games`. Below it the read cannot be served at all, and
#: the honest answer is to say so rather than to migrate somebody's database.
MIN_SCHEMA_VERSION = 4


class SourceUnreadable(RuntimeError):
    """The warehouse cannot serve this read, and migrating it is not ours to do."""


@dataclass(frozen=True)
class ReadOnlySource:
    """A read-only view of the warehouse, carrying the two attributes the
    read contract uses: `conn` and `path`.

    **This script must never write to the warehouse, and `get_warehouse()`
    does.** It migrates on open (`warehouse.py:1122-1127`), so publishing —
    or merely asking what a `--dry-run` would publish — silently upgraded the
    caller's database as a side effect. That is how the local warehouse went
    v3 to v6 during a dry run, destroying the premise of a migration test
    that read it.

    SQLite's `mode=ro` is the enforcement rather than a convention: a write
    through this connection raises instead of succeeding quietly. No PRAGMA
    is issued either, because `journal_mode` is itself a write on a database
    that is not already in WAL.
    """

    path: Path
    conn: sqlite3.Connection

    @classmethod
    def open(cls, path: Optional[Path] = None) -> "ReadOnlySource":
        path = Path(path) if path else WAREHOUSE_PATH
        if not path.exists():
            raise SourceUnreadable(
                f"no warehouse at {path}. Build it with build_warehouse, or "
                "point HARDWOOD_WAREHOUSE at the database to read."
            )
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        except sqlite3.OperationalError as exc:  # pragma: no cover - OS-level
            raise SourceUnreadable(f"cannot open {path} read-only: {exc}") from exc
        conn.row_factory = sqlite3.Row
        source = cls(path=path, conn=conn)
        try:
            source.schema_version()
        except Exception:
            source.close()
            raise
        return source

    def schema_version(self) -> int:
        """The version THIS database is at, which is not the code constant.

        Stamping `SCHEMA_VERSION` into the artifact describes the code that
        wrote it, not the data it read. A v4 database published under a v6
        stamp is a false provenance claim on every row, so the source is
        asked and the answer is what gets published.
        """
        try:
            row = self.conn.execute(
                "SELECT MAX(version) FROM schema_version"
            ).fetchone()
        except sqlite3.DatabaseError as exc:
            raise SourceUnreadable(
                f"{self.path} is not a readable warehouse: {exc}"
            ) from exc
        version = row[0] if row else None
        if version is None:
            raise SourceUnreadable(
                f"{self.path} records no schema version; it is not a warehouse "
                "this publisher can read."
            )
        if int(version) < MIN_SCHEMA_VERSION:
            raise SourceUnreadable(
                f"{self.path} is at schema v{version}; the player tables "
                f"arrived in v{MIN_SCHEMA_VERSION}. Run build_warehouse "
                "against it to migrate, then backfill_player_logs."
            )
        return int(version)

    def close(self) -> None:
        self.conn.close()


def _publish(path: Path, payload: Dict[str, Any]) -> None:
    """Write through a temporary file, then rename over the artifact.

    The rename is atomic on every platform this runs on, so a reader sees
    either the whole previous artifact or the whole new one — never a
    half-written file. The temporary carries the process id so two runs
    cannot overwrite each other's partial write, and it is removed on
    failure: a stray `player_history.tmp` left in the tree would be picked
    up by the workflow's `git add` and committed as a deployable file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, separators=(",", ":")))
        # Verified BEFORE the rename, not after. Checking the artifact once
        # it is already in place proves it is broken too late — the valid
        # file it replaced is gone. Nothing invalid ever reaches the
        # published path.
        verify(tmp, payload)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _published(path: Path) -> Optional[Dict[str, Any]]:
    """The artifact already on disk, or `None` if there is none to compare."""
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def coverage_lost(path: Path, payload: Dict[str, Any]) -> Optional[str]:
    """What this run would drop from the artifact already published.

    The same guard `build_history` applies to seasons and `forecast_season`
    to franchises, for the same reason: compared against what is actually on
    disk rather than against a constant. Both counts are cumulative over the
    whole corpus — an athlete never leaves it and a played game never
    unhappens — so a smaller number means the SOURCE lost rows, which is a
    decision someone makes rather than something a cron job does at 06:00.
    """
    previous = _published(path)
    if previous is None:
        return None
    losses = [
        f"{field}: {previous[field]} published, {payload[field]} in this run"
        for field in ("athletes", "observations")
        if isinstance(previous.get(field), int) and payload[field] < previous[field]
    ]
    return "; ".join(losses) or None


def retracted_observations(source) -> Set[Tuple[str, str]]:
    """`(provider:athlete_id, game_id)` for every audited retraction.

    Read from the correction history in the SOURCE, the only place a
    retraction is recorded (`player_ingest.apply_retractions`). A database
    predating that table has made none.
    """
    try:
        rows = source.conn.execute(
            "SELECT provider, athlete_id, game_id FROM "
            "courtgeek_player_game_corrections WHERE superseded_by_hash LIKE ?",
            (f"{RETRACTED_PREFIX}%",),
        ).fetchall()
    except sqlite3.OperationalError:
        return set()
    return {(f"{provider}:{athlete}", game) for provider, athlete, game in rows}


def _earlier(obs: Dict[str, Any], season: Optional[int]) -> bool:
    """True for an observation from a season before the one published."""
    return (
        season is not None
        and isinstance(obs.get("season"), int)
        and obs["season"] < season
    )


def removals(
    previous: Dict[str, Any],
    payload: Dict[str, Any],
    retracted: Set[Tuple[str, str]],
    season: Optional[int] = None,
) -> Tuple[List[str], List[str], List[str]]:
    """Published observations this run would drop:
    (retracted, earlier_season, unexplained).

    A drop is expected in three cases only. A game that slid out of a FULL
    window, older than the window's oldest game, is ordinary daily motion.
    A game named in an audited retraction was removed on purpose. A game
    whose own `season` is earlier than the season this run publishes left
    because the season turned over. Anything else — a current-season game
    missing from a window with room — is the source losing rows, and is
    unexplained.

    An athlete may leave only when his entry carried nothing (no games, no
    DNPs: the empty pre-season entries), or when every game it carried is
    from an earlier season. An entry with counts but no observations (a
    DNP-only player) may leave only on a verified rollover, when the whole
    previous artifact belongs to an earlier season.
    """
    retracted_out: List[str] = []
    season_out: List[str] = []
    unexplained: List[str] = []
    window = payload["window_max"]
    old_players = previous.get("players") or {}
    old_seasons = {
        o.get("season") for p in old_players.values() for o in p.get("observations") or []
    }
    rollover = bool(old_seasons) and all(
        _earlier({"season": s}, season) for s in old_seasons
    )
    for key, old in old_players.items():
        new = payload["players"].get(key)
        if new is None:
            games = old.get("observations") or []
            empty = not games and not old.get("completed_observations") and not old.get("dnp_games")
            if empty:
                season_out.append(f"{key}: empty entry")
                continue
            if (games and all(_earlier(o, season) for o in games)) or (not games and rollover):
                season_out.append(f"{key}: athlete has no season {season} games")
            else:
                unexplained.append(f"{key}: athlete absent")
            continue
        kept = new["observations"]
        ids = {o["game_id"] for o in kept}
        oldest = (kept[0]["date_utc"], kept[0]["game_id"]) if kept else None
        for obs in old.get("observations") or []:
            game = obs["game_id"]
            if game in ids:
                continue
            if (key, game) in retracted:
                retracted_out.append(f"{key} game {game}")
            elif len(kept) >= window and (obs["date_utc"], game) < oldest:
                continue
            elif _earlier(obs, season):
                season_out.append(f"{key} game {game} (season {obs['season']})")
            else:
                unexplained.append(f"{key} game {game}")
    return retracted_out, season_out, unexplained


def verify(path: Path, payload: Dict[str, Any]) -> None:
    """Read a written file back and confirm it is the artifact just built.

    A publish that reports success without this proves only that `write_text`
    did not raise. The frontend reader parses JSON off disk, so this parses
    the same bytes the same way. It runs on the TEMPORARY file, before the
    rename: a check performed after the rename establishes that the artifact
    is broken only once the good one it replaced is gone.
    """
    written = _published(path)
    if written is None:
        raise SourceUnreadable(f"{path} is missing or unparseable after writing")
    mismatched = [
        key
        for key in ("generated_at", "schema_version", "basis", "window_max",
                    "athletes", "observations")
        if written.get(key) != payload[key]
    ]
    if mismatched or len(written.get("players") or {}) != payload["athletes"]:
        raise SourceUnreadable(
            f"{path} does not match what was built "
            f"(differs on {', '.join(mismatched) or 'players'})"
        )


def build(
    warehouse,
    *,
    window: int = MAX_WINDOW,
    provider: Optional[str] = None,
    generated_at: Optional[str] = None,
    schema_version: Optional[int] = None,
    season: Optional[int] = None,
) -> Dict[str, Any]:
    """The artifact payload. Pure given the warehouse and the clock.

    `season` scopes every window, count and athlete. When that season has no
    completed game yet, the athletes of the latest earlier season are listed
    with empty histories for it — never with that season's games.
    """
    players: Dict[str, Any] = {}
    observations = 0
    athletes = iter_observed_athletes(warehouse, provider, season)
    if season is not None and not athletes:
        earlier = warehouse.conn.execute(
            "SELECT MAX(p.season) FROM courtgeek_player_games p "
            "JOIN games g ON g.game_id = p.game_id WHERE p.season < ?",
            (season,),
        ).fetchone()[0]
        if earlier is not None:
            athletes = iter_observed_athletes(warehouse, provider, earlier)
            logger.warning(
                "season %d has no completed games yet: listing %d athletes from "
                "season %d with empty season-%d histories",
                season, len(athletes), earlier, season,
            )
    for athlete_provider, athlete_id in athletes:
        history = read_player_history(
            warehouse, athlete_provider, athlete_id, window, season=season)
        if history is None:
            # Unreachable while the foreign key to `courtgeek_athletes` is
            # enforced, which is why there is no fixture for it. Kept because
            # an observation whose athlete row is missing is a broken join,
            # not an empty history, and it is reported rather than published
            # as a player with no name.
            logger.warning(
                "no identity row for %s:%s — skipped", athlete_provider, athlete_id
            )
            continue
        players[f"{athlete_provider}:{athlete_id}"] = history.as_dict()
        observations += len(history.observations)

    return {
        "generated_at": generated_at
        or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        # The SOURCE's version, not the code's: it describes the rows.
        "schema_version": SCHEMA_VERSION if schema_version is None else schema_version,
        # Not a forecast. Nothing in this file was produced by a model.
        "basis": "observed",
        "window_max": window,
        "athletes": len(players),
        "observations": observations,
        "players": players,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--window", type=int, default=MAX_WINDOW,
        help=f"observations published per athlete (default {MAX_WINDOW}, the "
             "widest window the read contract serves)",
    )
    parser.add_argument("--provider", default=None, help="limit to one provider")
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would be published and write nothing")
    parser.add_argument("--season", type=int, default=None,
                        help="ESPN season to publish (default: the current "
                             "season, July rollover)")
    parser.add_argument("--allow-shrink", action="store_true",
                        help="publish even though this run covers fewer "
                             "athletes or observations than the live artifact")
    args = parser.parse_args(argv)

    if args.window < 1:
        parser.error("--window must be at least 1")
    season = args.season or current_season()

    try:
        warehouse = ReadOnlySource.open()
        version = warehouse.schema_version()
    except SourceUnreadable as exc:
        logger.error("%s", exc)
        return 1

    try:
        payload = build(
            warehouse, window=args.window, provider=args.provider,
            schema_version=version, season=season,
        )
        retracted = retracted_observations(warehouse)
    except sqlite3.OperationalError as exc:
        # Read-only, so a missing table cannot be fixed by migrating here.
        # Reported with the command that fixes it rather than upgrading
        # somebody's database on their behalf.
        logger.error(
            "cannot read player tables in %s (%s). This database predates "
            "schema v4; run build_warehouse against it to migrate, then "
            "backfill_player_logs.",
            warehouse.path, exc,
        )
        return 1
    finally:
        warehouse.close()

    logger.info(
        "season %d: %d athletes, %d observations, window %d, source schema v%d",
        season, payload["athletes"], payload["observations"], payload["window_max"],
        payload["schema_version"],
    )
    if not payload["athletes"]:
        # An empty artifact would read as "no player has ever played". The
        # warehouse having no player rows is a real state and it is reported,
        # but it does not overwrite a file that has them.
        logger.error(
            "no observed athletes in %s — nothing published. Run "
            "backfill_player_logs first, or point HARDWOOD_WAREHOUSE at the "
            "database that holds them.",
            warehouse.path,
        )
        return 1

    out = Path(args.out_dir) / FILENAME
    lost = coverage_lost(out, payload)
    if lost and not args.allow_shrink:
        # The shrinks that are not a loss: every observation that left the
        # artifact is an audited retraction, belongs to an earlier season, or
        # slid out of a full window. Checked observation by observation against
        # the live file, so neither can carry another missing row through.
        retracted_out, season_out, unexplained = removals(
            _published(out), payload, retracted, season)
        if (retracted_out or season_out) and not unexplained:
            if retracted_out:
                logger.warning(
                    "smaller artifact accepted (%s): every removed observation is "
                    "%san audited retraction: %s", lost,
                    "an earlier-season game or " if season_out else "",
                    "; ".join(retracted_out),
                )
            if season_out:
                logger.warning(
                    "smaller artifact accepted (%s): %d removals from seasons "
                    "before %d, e.g. %s", lost, len(season_out), season,
                    "; ".join(season_out[:5]),
                )
            lost = None
        elif unexplained:
            logger.error("observations missing without a retraction or a "
                         "season change: %s", "; ".join(unexplained[:20]))
    if lost and not args.allow_shrink:
        # The live artifact is still correct; this run's is smaller than it.
        # Serving fewer games than yesterday is a data loss somewhere
        # upstream, and the previous file stays up until someone says so.
        logger.error(
            "this run would shrink the published artifact (%s). %s "
            "Pass --allow-shrink only when the coverage genuinely went away.",
            lost,
            "Nothing published." if not args.dry_run else "Dry run; nothing published.",
        )
        return 1
    if lost:
        logger.warning("publishing a smaller artifact by request: %s", lost)

    if args.dry_run:
        logger.info("dry run: would publish %s", out)
        return 0

    try:
        _publish(out, payload)
    except (OSError, SourceUnreadable) as exc:
        # The rename is the last step and it did not happen, so whatever was
        # published before this run is still published.
        logger.error("publication failed, previous artifact left in place: %s", exc)
        return 1
    logger.info(
        "wrote %s (%d bytes), verified", out, out.stat().st_size,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
