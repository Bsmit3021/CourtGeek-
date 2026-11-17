"""Backfill CourtGeek player box scores for completed games.

    python3 -m backend.scripts.backfill_player_logs --current-season --limit 5
    python3 -m backend.scripts.backfill_player_logs --seasons 2027

One HTTP request per game against somebody else's public API, through the
existing `ESPNClient` so this inherits its rate limiter, its three bounded
retries and its 429 backoff rather than growing a second set.

**Resume is derived, not tracked.** A game is treated as done when its
rows are already in `courtgeek_player_games`, so an interrupted run is
restarted by running it again and there is no progress table to go stale.

*Presence alone is not enough, and nor is a plausible row count.* Each row
records `source_line_count` — how many storable lines the payload carried —
so a game is complete when the rows present equal the number the provider
published. That is a fact carried by the data, not an inference from how
many rows happen to be there: a game that lost six of twenty-eight lines
still clears any floor, and only the recorded count catches it.

Rows written before schema v6 carry no count and are treated as
incomplete, so one further run stamps them and confirms them. A game the
previous run could not reconcile is re-fetched as well. Re-fetching a game
that was in fact whole costs one request and writes nothing, so the check
errs towards fetching.

Games ESPN publishes with no player coverage are the exception: they
produce no rows, so nothing would mark them done and every later run
would fetch them again. They are recorded in the run report and skipped
on the next run unless `--retry-empty` is passed.

Scope: completed games only. `games` is the warehouse's results-only
table, and each summary is checked again for `status.type.completed`
before anything is written, so a game is ingested on the provider's own
word twice over and never because its tipoff has passed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from backend.services.data.player_box import BoxScoreError, parse_box_score
from backend.services.data.player_ingest import (
    IngestError,
    RetractionError,
    apply_retractions,
    ingest_box_score,
)
from backend.services.data.warehouse import (
    SEASON_TYPE_PLAY_IN,
    SEASON_TYPE_POSTSEASON,
    SEASON_TYPE_REGULAR,
    Warehouse,
    get_warehouse,
)
from backend.services.espn.client import current_season, get_espn_client

logger = logging.getLogger(__name__)

# The same three types `build_winprob` ingests. Preseason is excluded: its
# player coverage is patchy before ~2009 and no R0 surface reads it.
BACKFILL_TYPES = (SEASON_TYPE_REGULAR, SEASON_TYPE_POSTSEASON, SEASON_TYPE_PLAY_IN)

# `build_winprob.REQUEST_DELAY`, deliberately the same number. The client's
# own limiter caps bursts; this paces a long run on top of it.
REQUEST_DELAY = 1.0

# A floor kept as a second line of defence for rows that predate
# `source_line_count`, and as a sanity bound on the count itself. Ten is
# the minimum a completed NBA box score can carry: five a side must start.
MIN_PLAYER_ROWS = 10

REPORT_PATH = (
    Path(__file__).resolve().parents[2]
    / "data/diagnostics/player_backfill_status.json"
)


@dataclass
class BackfillReport:
    seasons: List[int] = field(default_factory=list)
    attempted: int = 0
    completed: int = 0
    skipped_existing: int = 0
    #: Provider published the game with no athletes at all.
    missing_coverage: List[str] = field(default_factory=list)
    #: Summary said the game is not final after all.
    not_final: List[str] = field(default_factory=list)
    #: Fetch or parse or write failed. Never counted as completed.
    failed: Dict[str, str] = field(default_factory=dict)
    rows_inserted: int = 0
    rows_updated: int = 0
    rows_unchanged: int = 0
    #: Athletes the provider listed with neither a DNP nor a statistic.
    coverage_gaps: int = 0
    #: Games whose stored row count disagreed with the payload.
    reconciliation_failures: Dict[str, str] = field(default_factory=dict)
    #: Games stored without lines ESPN published with no usable athlete id
    #: and no participation (`IngestResult.identity_omissions`). Their
    #: identifiable lines are complete; these lines are not in them.
    identity_omissions: Dict[str, List[str]] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "source": "espn",
            "attempted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seasons": self.seasons,
            "attempted": self.attempted,
            "completed": self.completed,
            "skipped_existing": self.skipped_existing,
            "missing_coverage": sorted(self.missing_coverage),
            "not_final": sorted(self.not_final),
            "failed": self.failed,
            "rows": {
                "inserted": self.rows_inserted,
                "updated": self.rows_updated,
                "unchanged": self.rows_unchanged,
                "coverage_gaps": self.coverage_gaps,
            },
            "reconciliation_failures": self.reconciliation_failures,
            "identity_omissions": self.identity_omissions,
        }


# Complete means: every row agrees on how many lines the payload carried,
# that many rows are present, and the number is at least the floor. A game
# whose rows predate v6 has a NULL count and fails the first condition.
_COMPLETE_SQL = """
    SELECT game_id FROM courtgeek_player_games
    GROUP BY game_id
    HAVING COUNT(source_line_count) = COUNT(*)
       AND MIN(source_line_count) = MAX(source_line_count)
       AND COUNT(*) = MAX(source_line_count)
       AND COUNT(*) >= ?
"""


def already_ingested(warehouse: Warehouse, *, minimum: int = MIN_PLAYER_ROWS) -> set:
    """Games the data itself says are whole."""
    return {
        str(row["game_id"])
        for row in warehouse.conn.execute(_COMPLETE_SQL, (minimum,))
    }


def incomplete(warehouse: Warehouse, *, minimum: int = MIN_PLAYER_ROWS) -> set:
    """Games holding rows that do not add up to a finished box score."""
    stored = {
        str(row["game_id"])
        for row in warehouse.conn.execute(
            "SELECT DISTINCT game_id FROM courtgeek_player_games"
        )
    }
    return stored - already_ingested(warehouse, minimum=minimum)


# Kept as the older, weaker name used by the floor-only check.
underpopulated = incomplete


def read_report(path: Path = REPORT_PATH) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_report(report: BackfillReport, path: Path = REPORT_PATH) -> dict:
    payload = report.as_dict()
    # Carry forward games already known to have no coverage, so a later run
    # does not re-fetch what the provider has already declined to publish.
    previous = read_report(path).get("missing_coverage") or []
    payload["missing_coverage"] = sorted(set(payload["missing_coverage"]) | set(previous))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n")
    tmp.replace(path)
    return payload


def pending_games(
    warehouse: Warehouse,
    seasons: Sequence[int],
    *,
    limit: Optional[int] = None,
    skip: Optional[set] = None,
    unreconciled: Optional[set] = None,
) -> List[str]:
    """Completed games still needing a fetch, oldest first.

    Read from `games`, which holds results only — a row there is a game the
    provider reported as played, and `validate_warehouse_integrity` enforces
    that. Nothing here looks at a clock.

    Pending means: no rows, too few rows, or the previous run could not
    reconcile it. `skip` removes games already known to have no coverage.
    """
    done = already_ingested(warehouse) - set(unreconciled or ())
    done |= (skip or set())
    out: List[str] = []
    for row in warehouse.iter_games(seasons=list(seasons), season_types=BACKFILL_TYPES):
        game_id = str(row["game_id"])
        if game_id in done:
            continue
        out.append(game_id)
        if limit and len(out) >= limit:
            break
    return out


def drifted_games(warehouse: Warehouse, seasons: Sequence[int]) -> set:
    """Complete games whose player rows no longer add up to the team totals.

    `games` is rewritten from ESPN every run but a complete game's player rows
    are never fetched again, so a provider's later stat correction lands on the
    team side only. Re-fetching exactly these games lets `ingest_box_score`
    archive and replace the revised lines through its normal hash comparison.
    A game with a recorded reconciliation exception is left to that entry's
    reviewed path, so nothing here can clear it.
    """
    from backend.scripts import validate_warehouse_integrity as integrity

    try:
        manifest = json.loads(integrity.COVERAGE_MANIFEST.read_text())
    except (OSError, ValueError):
        return set()
    exceptions, _problems = integrity._exception_index(manifest, warehouse.conn)
    recorded = {game for game, _team in exceptions}
    findings, _rows, _absent = integrity.reconcile_team_games(warehouse.conn, exceptions)
    in_seasons = {
        str(row["game_id"])
        for row in warehouse.iter_games(seasons=list(seasons), season_types=BACKFILL_TYPES)
    }
    return {
        f.game_id for f in findings
        if f.classification == integrity.UNEXPLAINED and f.game_id in in_seasons
        and f.game_id not in recorded and set(f.differences) <= {"pts", "reb", "ast"}
    }


def require_reference_data(warehouse: Warehouse) -> None:
    """Teams and games must be ingested before any player line.

    Player rows carry foreign keys into `teams`, and the writer refuses to
    invent a franchise. Running this against an empty warehouse would fail
    once per game instead of once.
    """
    teams = warehouse.conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
    games = warehouse.conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    if not teams or not games:
        raise RuntimeError(
            f"reference data missing (teams={teams}, games={games}); "
            "run build_warehouse before backfilling player logs"
        )


def _reconcile(warehouse: Warehouse, game_id: str, expected: int) -> Optional[str]:
    """Stored rows must equal the storable lines the payload carried."""
    stored = warehouse.conn.execute(
        "SELECT COUNT(*) FROM courtgeek_player_games WHERE game_id = ?", (game_id,)
    ).fetchone()[0]
    if stored != expected:
        return f"payload carried {expected} storable lines, warehouse holds {stored}"
    return None


def process_game(
    warehouse: Warehouse,
    game_id: str,
    payload: Optional[dict],
    report: BackfillReport,
    *,
    fetched_at: Optional[str] = None,
) -> None:
    """Parse, write and reconcile one already-fetched game.

    Records the outcome on `report` and never raises: one bad game must
    not end a run that has thousands to go. The writer is transactional
    per game, so a failure leaves that game absent rather than half there.
    """
    report.attempted += 1
    fetched_at = fetched_at or datetime.now(timezone.utc).isoformat(timespec="seconds")

    if payload is None:
        report.failed[game_id] = "fetch: no payload"
        return
    try:
        parsed = parse_box_score(payload)
    except BoxScoreError as exc:
        report.failed[game_id] = f"parse: {exc}"
        return
    if parsed.game_id != str(game_id):
        report.failed[game_id] = f"parse: payload is for game {parsed.game_id}"
        return
    try:
        result = ingest_box_score(warehouse, parsed, fetched_at=fetched_at)
    except Exception as exc:  # noqa: BLE001 - recorded, not raised
        report.failed[game_id] = f"write: {exc}"
        return

    if result.reason == "not_final":
        # The warehouse said played, this summary says otherwise. The
        # provider's current word wins and the game is left for later.
        report.not_final.append(game_id)
        return
    if result.reason in ("no_player_coverage", "no_storable_lines"):
        report.missing_coverage.append(game_id)
        return

    if result.identity_omissions:
        report.identity_omissions[game_id] = result.identity_omissions
        logger.warning("game %s: omitted %d line(s) with no athlete id and no "
                       "participation: %s", game_id, len(result.identity_omissions),
                       "; ".join(result.identity_omissions))

    expected = len(parsed.lines) - len(result.coverage_gaps)
    if problem := _reconcile(warehouse, game_id, expected):
        report.reconciliation_failures[game_id] = problem

    report.completed += 1
    report.rows_inserted += result.inserted
    report.rows_updated += result.updated
    report.rows_unchanged += result.unchanged
    report.coverage_gaps += len(result.coverage_gaps)


def backfill(
    warehouse: Warehouse,
    game_ids: Sequence[str],
    fetch: Callable[[str], Optional[dict]],
    *,
    delay: float = REQUEST_DELAY,
    sleep: Callable[[float], None] = time.sleep,
    report: Optional[BackfillReport] = None,
) -> BackfillReport:
    """Synchronous runner. `fetch` returns a summary payload or None.

    Injected rather than hardwired so a test drives this from recorded
    fixtures with no provider and no clock.
    """
    report = report or BackfillReport()
    for index, game_id in enumerate(game_ids):
        if index and delay:
            sleep(delay)
        try:
            payload = fetch(game_id)
        except Exception as exc:  # noqa: BLE001
            report.attempted += 1
            report.failed[game_id] = f"fetch: {exc}"
            continue
        process_game(warehouse, game_id, payload, report)
        if report.attempted % 25 == 0:
            logger.info(
                "  %d/%d — %d completed, %d no coverage, %d failed",
                report.attempted, len(game_ids), report.completed,
                len(report.missing_coverage), len(report.failed),
            )
    return report


async def _run_async(args, warehouse: Warehouse, seasons: List[int]) -> BackfillReport:
    """The live path: the same per-game work, fed by the shared client.

    Fetched and written one game at a time rather than gathered, so the
    pacing is real and an interruption leaves a consistent warehouse.
    """
    previous = read_report()
    skip = set() if args.retry_empty else set(previous.get("missing_coverage") or [])
    unreconciled = set(previous.get("reconciliation_failures") or {})
    unreconciled |= drifted_games(warehouse, seasons)
    pending = pending_games(warehouse, seasons, limit=args.limit, skip=skip,
                            unreconciled=unreconciled)
    logger.info("%d games to fetch across seasons %s", len(pending), seasons)
    report = BackfillReport(seasons=seasons)
    if not pending:
        logger.info("nothing to do")
        return report

    client = get_espn_client()
    try:
        for index, game_id in enumerate(pending):
            if index and args.delay:
                await asyncio.sleep(args.delay)
            try:
                # No cache: a backfill reads each game once, and a cached
                # copy could only hide a correction.
                payload = await client.get_summary(game_id, use_cache=False)
            except Exception as exc:  # noqa: BLE001
                report.attempted += 1
                report.failed[game_id] = f"fetch: {exc}"
                continue
            process_game(warehouse, game_id, payload, report)
            if report.attempted % 25 == 0:
                logger.info(
                    "  %d/%d — %d completed, %d no coverage, %d failed",
                    report.attempted, len(pending), report.completed,
                    len(report.missing_coverage), len(report.failed),
                )
    finally:
        await client.close()
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--seasons", help="2027, or a 2025-2027 range")
    group.add_argument("--current-season", action="store_true")
    parser.add_argument("--limit", type=int, help="stop after this many games")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY,
                        help=f"seconds between requests (default {REQUEST_DELAY})")
    parser.add_argument("--retry-empty", action="store_true",
                        help="re-fetch games previously found to have no coverage")
    parser.add_argument("--dry-run", action="store_true",
                        help="list what would be fetched and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.current_season:
        seasons = [current_season()]
    elif "-" in args.seasons:
        lo, hi = args.seasons.split("-", 1)
        seasons = list(range(int(lo), int(hi) + 1))
    else:
        seasons = [int(args.seasons)]

    warehouse = get_warehouse()
    require_reference_data(warehouse)

    # Before candidate selection: a retraction re-stamps its game's line
    # count, and resume must read the game as complete afterwards. A refusal
    # does not stop tonight's games being ingested, but it fails the run,
    # so the workflow does not publish over a row it was told is wrong.
    retraction_refused = None
    try:
        outcomes = apply_retractions(warehouse, dry_run=args.dry_run)
    except RetractionError as exc:
        retraction_refused = str(exc)
        logger.error("retraction refused, nothing retracted: %s", exc)
    else:
        for r, outcome in outcomes.items():
            logger.info("retraction %s:%s game %s (%s): %s%s", r.provider,
                        r.athlete_id, r.game_id, r.reason, outcome,
                        " (dry run)" if args.dry_run and outcome == "retracted" else "")

    if args.dry_run:
        previous = read_report()
        skip = set() if args.retry_empty else set(
            previous.get("missing_coverage") or [])
        pending = pending_games(
            warehouse, seasons, limit=args.limit, skip=skip,
            unreconciled=set(previous.get("reconciliation_failures") or {})
            | drifted_games(warehouse, seasons))
        logger.info("%d games would be fetched across seasons %s", len(pending), seasons)
        for game_id in pending[:20]:
            logger.info("  %s", game_id)
        return 1 if retraction_refused else 0

    report = asyncio.run(_run_async(args, warehouse, seasons))
    write_report(report)
    logger.info(
        "done: %d attempted, %d completed, %d skipped, %d no coverage, "
        "%d not final, %d failed | rows +%d ~%d =%d, %d gaps",
        report.attempted, report.completed, report.skipped_existing,
        len(report.missing_coverage), len(report.not_final), len(report.failed),
        report.rows_inserted, report.rows_updated, report.rows_unchanged,
        report.coverage_gaps,
    )
    if report.reconciliation_failures:
        logger.error("reconciliation failed for %d games: %s",
                     len(report.reconciliation_failures),
                     report.reconciliation_failures)
        return 1
    return 1 if report.failed or retraction_refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
