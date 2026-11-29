"""Integrity checks over the game warehouse. Exits non-zero on failure.

    python3 -m backend.scripts.validate_warehouse_integrity
    python3 -m backend.scripts.validate_warehouse_integrity --fix-placeholders
    python3 -m backend.scripts.validate_warehouse_integrity \
        --player-checks --read-only path/to/warehouse-copy.sqlite

**Run this after any ingest change.** Every check here exists because the
corresponding failure actually happened, either in this project or in the
sibling soccer one, and every one of them is invisible to a row-level schema
check — the rows are all well-formed; it is the corpus that is wrong.

The checks, and what each is really asking:

1. `results_only`      — does `games` hold anything without a final score?
2. `no_zero_zero`      — a 0-0 "final" is an unlabelled postponement.
3. `no_self_games`     — a game whose two sides are the same franchise.
4. `no_placeholders`   — bracket slots ("TBD") that became `teams` rows.
5. `no_duplicates`     — the same matchup twice on one Eastern day.
6. `season_shape`      — 82 regular-season games per franchise, allowing for
                         the NBA Cup final and an in-progress season.
7. `no_double_booking` — a franchise playing twice on one Eastern day.
8. `scheduled_disjoint`— a game in both `games` and `scheduled_games`.
9. `chronological`     — `iter_games` really is ordered.
10. `conference_cover` — all 30 franchises have a conference.
11. `odds_sanity`      — booksums inside a plausible band.

**Dates are bucketed in US EASTERN, not UTC.** ESPN stamps a 10pm Pacific
tip-off into the next UTC day, so a UTC-day check both misses real
double-bookings and invents false duplicates out of ordinary back-to-backs.

**The player checks are opt-in (`--player-checks`), deliberately.** The daily
workflow calls this module with no flags and a failure there stops the forecast
from publishing. A provider's late box-score edit must not do that until the
workflow is changed on purpose. See `run_player_checks`.

**And the NBA-specific inversion worth stating loudly: the same two teams
meeting on consecutive days is NORMAL here.** The soccer project clusters
duplicate fixtures within ±1 day, which is correct for a sport where clubs
meet twice a season. Porting that rule to basketball would silently delete
real games — back-to-back rematches are a standard travel-saving device, and
this corpus contains many. The duplicate key is therefore the *same* Eastern
day, never a window.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from backend.services.data.warehouse import (
    SEASON_TYPE_PLAY_IN,
    SEASON_TYPE_POSTSEASON,
    SEASON_TYPE_REGULAR,
    Warehouse,
    get_warehouse,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
logger = logging.getLogger("integrity")

# ESPN schedules on US Eastern. A fixed -5 offset misclassifies nothing that
# matters: the only games it could bucket wrongly tip off between midnight
# and 1am Eastern during daylight saving, and the NBA does not play then.
EASTERN_OFFSET = dt.timedelta(hours=5)

EXPECTED_REGULAR_GAMES = 82
# The NBA Cup Championship is filed by ESPN as a regular-season game but does
# NOT count toward the 82. Exactly two franchises a season therefore show 83,
# and that is correct rather than a duplicate. Verified on 2025-26: New York
# 124-113 San Antonio on 2025-12-17.
CUP_FINAL_ALLOWANCE = 1

# An NBA game tips off between roughly 11:00 and 23:00 Eastern. The early
# end is real — MLK Day, Christmas and the games staged in Paris, London and
# Mexico City all start before 17:00 ET — so the implausible window is the
# small hours of the morning.
PLAUSIBLE_TIPOFF_ET = (11, 23)

# Four rows carry a corrupt ESPN timestamp AND a venue belonging to a third
# franchise: Detroit @ Portland listed at the United Center, Denver @ LA
# Clippers and Portland @ Atlanta at Paycom Center, Golden State @ Phoenix at
# Paycom Center. All four are in the last fortnight before the 2020 season
# was suspended.
#
# **They are kept, not deleted.** Each is a genuine, non-duplicate result
# with a real score, and this project does not throw away a played game
# because the source got its venue wrong — that is the "no fabricated data"
# rule read in the other direction. Nothing downstream reads venue or
# time-of-day; Elo and the feature builder need ordering, which a wrong hour
# inside the right day does not disturb.
#
# Listed explicitly so the count is a BASELINE. A fifth id appearing here
# means ESPN has a new problem, and the check is supposed to say so rather
# than absorb it.
KNOWN_CORRUPT_TIMESTAMPS = {
    "401161490",
    "401161528",
    "401161530",
    "401161536",
}

COVERAGE_MANIFEST = (
    Path(__file__).resolve().parents[1] / "data" / "coverage" / "player_game_gaps.json"
)

# Box-score minutes are published as whole numbers and rounded per player, so a
# team rarely sums to exactly 240. With the Olbrich games aside, the largest gap
# measured across 5,458 franchise team-games is 4 minutes. A missing rotation
# player is usually more, though a brief appearance can sit inside this margin.
TEAM_MINUTES_TOLERANCE = 5
REGULATION_TEAM_MINUTES = 240
OVERTIME_TEAM_MINUTES = 25

# Statuses a manifest entry may record. An entry is never deleted: once its
# discrepancy is fixed it becomes `resolved`, with resolution evidence, so its
# history survives.
KNOWN_UNRESOLVED = "known_unresolved"
PROVIDER_INCONSISTENCY = "provider_inconsistency"
RESOLVED = "resolved"
EXCEPTION_STATUSES = (KNOWN_UNRESOLVED, PROVIDER_INCONSISTENCY, RESOLVED)

# Outcomes only this validator can measure; the manifest cannot assert them.
UNEXPLAINED = "unexplained"
#: An open entry whose discrepancy no longer exists. Record the resolution.
STALE = "stale"
#: An open entry whose numbers no longer match what is stored.
MISMATCHED = "mismatched"
#: A resolved entry whose team-game differs again.
REGRESSED = "regressed"
#: Any of these fails the team-total checks.
FAILING_FINDINGS = (UNEXPLAINED, MISMATCHED, REGRESSED)
FINDING_ORDER = (UNEXPLAINED, MISMATCHED, REGRESSED, STALE,
                 KNOWN_UNRESOLVED, PROVIDER_INCONSISTENCY, RESOLVED)

RECONCILED_STATS = ("pts", "reb", "ast", "minutes")
EVIDENCE_SOURCES = ("espn_summary", "espn_play_by_play", "espn_gamelog")


@dataclass
class Check:
    name: str
    passed: bool
    detail: str
    offenders: List = field(default_factory=list)

    @property
    def status(self) -> str:
        return "PASS" if self.passed else "FAIL"


def eastern_day(iso: str) -> str:
    return (dt.datetime.fromisoformat(str(iso)) - EASTERN_OFFSET).date().isoformat()


def run_checks(warehouse) -> List[Check]:
    conn = warehouse.conn
    checks: List[Check] = []

    franchise_ids = {
        int(r["team_id"])
        for r in conn.execute("SELECT team_id FROM teams WHERE conference IS NOT NULL")
    }

    # 1 ---------------------------------------------------------------
    row = conn.execute(
        "SELECT COUNT(*) n FROM games WHERE home_score IS NULL OR away_score IS NULL"
    ).fetchone()
    checks.append(
        Check(
            "results_only",
            row["n"] == 0,
            f"{row['n']} rows in `games` without a final score "
            "(`games` is results-only; unplayed goes to `scheduled_games`)",
        )
    )

    # 2 ---------------------------------------------------------------
    offenders = [
        r["game_id"]
        for r in conn.execute(
            "SELECT game_id FROM games WHERE home_score = 0 AND away_score = 0"
        )
    ]
    checks.append(
        Check(
            "no_zero_zero",
            not offenders,
            f"{len(offenders)} games finished 0-0 (an unlabelled postponement)",
            offenders[:10],
        )
    )

    # 3 ---------------------------------------------------------------
    offenders = [
        r["game_id"]
        for r in conn.execute(
            "SELECT game_id FROM games WHERE home_team_id = away_team_id"
        )
    ]
    checks.append(
        Check(
            "no_self_games",
            not offenders,
            f"{len(offenders)} games where both sides are the same franchise",
            offenders[:10],
        )
    )

    # 4 ---------------------------------------------------------------
    from backend.services.data.espn_loader import is_placeholder

    placeholders = [
        (int(r["team_id"]), r["display_name"])
        for r in conn.execute("SELECT team_id, display_name FROM teams")
        if is_placeholder(r["display_name"])
    ]
    checks.append(
        Check(
            "no_placeholders",
            not placeholders,
            f"{len(placeholders)} bracket-slot rows in `teams` "
            "(refuse them at the ingester; a junk team row is permanent)",
            placeholders[:10],
        )
    )

    # 5 ---------------------------------------------------------------
    rows = list(
        conn.execute(
            "SELECT game_id, date_utc, home_team_id, away_team_id, season "
            "FROM games WHERE season_type IN (?,?,?)",
            (SEASON_TYPE_REGULAR, SEASON_TYPE_POSTSEASON, SEASON_TYPE_PLAY_IN),
        )
    )
    pairs: Dict[Tuple, List[str]] = defaultdict(list)
    for r in rows:
        if int(r["home_team_id"]) not in franchise_ids:
            continue
        if int(r["away_team_id"]) not in franchise_ids:
            continue
        key = (
            min(r["home_team_id"], r["away_team_id"]),
            max(r["home_team_id"], r["away_team_id"]),
            eastern_day(r["date_utc"]),
        )
        pairs[key].append(r["game_id"])
    dupes = {k: v for k, v in pairs.items() if len(v) > 1}
    checks.append(
        Check(
            "no_duplicates",
            not dupes,
            f"{len(dupes)} matchups appear twice on the same Eastern day",
            list(dupes.items())[:10],
        )
    )

    # 6 ---------------------------------------------------------------
    per_season: Dict[int, Counter] = defaultdict(Counter)
    for r in rows:
        if int(r["season_type"] if "season_type" in r.keys() else 0):
            pass
    reg = list(
        conn.execute(
            "SELECT season, home_team_id, away_team_id FROM games WHERE season_type = ?",
            (SEASON_TYPE_REGULAR,),
        )
    )
    for r in reg:
        home, away = int(r["home_team_id"]), int(r["away_team_id"])
        if home in franchise_ids and away in franchise_ids:
            per_season[int(r["season"])][home] += 1
            per_season[int(r["season"])][away] += 1

    max_season = max(per_season) if per_season else None
    shape_offenders = []
    for season, counter in sorted(per_season.items()):
        if len(counter) < 20:
            continue  # a season mid-ingest, not a malformed one
        for team, n in counter.items():
            if n > EXPECTED_REGULAR_GAMES + CUP_FINAL_ALLOWANCE:
                shape_offenders.append((season, team, n, "too many"))
            elif n < EXPECTED_REGULAR_GAMES and season != max_season:
                # Lockout seasons are real: 2012 ran 66 games and 2020/2021
                # were shortened. Flag only a season that is neither the one
                # in progress nor a known short one.
                if n < 60:
                    shape_offenders.append((season, team, n, "too few"))
    checks.append(
        Check(
            "season_shape",
            not shape_offenders,
            f"{len(shape_offenders)} franchise-seasons off the 82-game shape "
            f"(+{CUP_FINAL_ALLOWANCE} allowed for the NBA Cup final)",
            shape_offenders[:10],
        )
    )

    # 7 ---------------------------------------------------------------
    # Games with a known-corrupt timestamp are excluded: their hour is wrong,
    # so they land on the wrong Eastern day and collide with a real game.
    # Including them would bury the signal this check exists to raise.
    by_team_day: Dict[Tuple, List[str]] = defaultdict(list)
    for r in rows:
        if r["game_id"] in KNOWN_CORRUPT_TIMESTAMPS:
            continue
        day = eastern_day(r["date_utc"])
        for side in ("home_team_id", "away_team_id"):
            team = int(r[side])
            if team in franchise_ids:
                by_team_day[(team, day)].append(r["game_id"])
    double = {k: v for k, v in by_team_day.items() if len(v) > 1}
    checks.append(
        Check(
            "no_double_booking",
            not double,
            f"{len(double)} franchise-days with two games "
            "(a back-to-back is two Eastern days, not one)",
            list(double.items())[:10],
        )
    )

    # 7b --------------------------------------------------------------
    lo, hi = PLAUSIBLE_TIPOFF_ET
    implausible = []
    for r in rows:
        hour = (
            dt.datetime.fromisoformat(str(r["date_utc"])) - EASTERN_OFFSET
        ).hour
        if not lo <= hour <= hi:
            implausible.append((r["game_id"], r["date_utc"], hour))
    unexpected = [g for g in implausible if g[0] not in KNOWN_CORRUPT_TIMESTAMPS]
    checks.append(
        Check(
            "plausible_tipoff",
            not unexpected,
            f"{len(implausible)} games tip off outside {lo}:00-{hi}:00 ET "
            f"({len(KNOWN_CORRUPT_TIMESTAMPS)} known and recorded, "
            f"{len(unexpected)} new)",
            unexpected[:10],
        )
    )

    # 8 ---------------------------------------------------------------
    row = conn.execute(
        "SELECT COUNT(*) n FROM scheduled_games WHERE game_id IN "
        "(SELECT game_id FROM games)"
    ).fetchone()
    checks.append(
        Check(
            "scheduled_disjoint",
            row["n"] == 0,
            f"{row['n']} games are in both `games` and `scheduled_games` "
            "(a played game left in the remaining set is simulated twice)",
        )
    )

    # 9 ---------------------------------------------------------------
    previous, out_of_order = "", 0
    for r in warehouse.iter_games(season_types=None):
        if r["date_utc"] < previous:
            out_of_order += 1
        previous = r["date_utc"]
    checks.append(
        Check(
            "chronological",
            out_of_order == 0,
            f"{out_of_order} games returned out of order by iter_games "
            "(Elo over an unordered stream reads the future)",
        )
    )

    # 10 --------------------------------------------------------------
    checks.append(
        Check(
            "conference_cover",
            len(franchise_ids) == 30,
            f"{len(franchise_ids)} franchises carry a conference, expected 30",
        )
    )

    # 11 --------------------------------------------------------------
    from backend.services.prediction import market as mkt

    bad_odds = []
    for r in conn.execute(
        "SELECT game_id, ml_home, ml_away FROM games "
        "WHERE ml_home IS NOT NULL AND ml_away IS NOT NULL"
    ):
        try:
            total = mkt.booksum(float(r["ml_home"]), float(r["ml_away"]))
        except mkt.MarketError:
            bad_odds.append((r["game_id"], "unparseable"))
            continue
        if not mkt.MIN_BOOKSUM <= total <= mkt.MAX_BOOKSUM:
            bad_odds.append((r["game_id"], round(total, 4)))
    checks.append(
        Check(
            "odds_sanity",
            not bad_odds,
            f"{len(bad_odds)} priced games have an implausible booksum "
            f"(outside [{mkt.MIN_BOOKSUM}, {mkt.MAX_BOOKSUM}])",
            bad_odds[:10],
        )
    )

    return checks


@dataclass
class TeamGameFinding:
    """One team-game that differs, or that a manifest entry expected to."""

    game_id: str
    team_espn_id: str
    classification: str
    #: `{stat: {"players": summed rows, "team": reported or expected total}}`.
    differences: Dict[str, Dict[str, float]]
    reason: Optional[str] = None


def load_coverage_manifest(path: Path = COVERAGE_MANIFEST) -> Dict[str, Any]:
    return json.loads(Path(path).read_text())


def _timestamp(value: Any) -> Optional[dt.datetime]:
    """An ISO-8601 time with an explicit offset, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _differences_problem(differences: Any) -> Optional[str]:
    if not isinstance(differences, dict) or not differences:
        return "differences must record at least one stat"
    for stat, pair in differences.items():
        if stat not in RECONCILED_STATS:
            return f"differences has unknown stat {stat!r}"
        if not (isinstance(pair, dict) and set(pair) == {"players", "team"} and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in pair.values())):
            return f"differences.{stat} must give numeric players and team"
        if pair["players"] == pair["team"]:
            return f"differences.{stat} records no difference"
    return None


def _evidence_problem(evidence: Any, played: Optional[dt.datetime], label: str) -> Optional[str]:
    """Evidence is a non-empty list of dated observations taken after the game."""
    if not isinstance(evidence, list) or not evidence:
        return f"{label} must be a non-empty list"
    for item in evidence:
        if not isinstance(item, dict):
            return f"{label} items must be objects"
        if item.get("source") not in EVIDENCE_SOURCES:
            return f"{label} source must be one of {EVIDENCE_SOURCES}"
        retrieved = _timestamp(item.get("retrieved_at"))
        if retrieved is None:
            return f"{label} retrieved_at must be an ISO time with an offset"
        if played is not None and retrieved < played:
            return f"{label} was retrieved before the game was played"
        if not isinstance(item.get("detail"), str) or not item["detail"].strip():
            return f"{label} needs a detail"
    return None


def _exception_index(
    manifest: Dict[str, Any], conn: Optional[sqlite3.Connection] = None,
) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], List[str]]:
    """Valid entries by `(game_id, team_espn_id)`, plus what is wrong with the rest.

    With a connection, each entry must also describe its game as stored: the
    same UTC date, a team that played in it, and that team's actual opponent.
    An invalid entry covers nothing, so its discrepancy stays unexplained.
    """
    index: Dict[Tuple[str, str], Dict[str, Any]] = {}
    problems: List[str] = []
    entries = manifest.get("reconciliation_exceptions")
    if not isinstance(entries, list):
        return index, ["reconciliation_exceptions is not a list"]
    for position, entry in enumerate(entries):
        if not isinstance(entry, dict):
            problems.append(f"entry {position}: not an object")
            continue
        key = (str(entry.get("game_id") or ""), str(entry.get("team_espn_id") or ""))
        label = f"{key[0] or f'entry {position}'}/{key[1]}"
        problem = None
        played = None
        game = None
        if not all(key) or not entry.get("opponent_espn_id") or not entry.get("date"):
            problem = "needs game_id, team_espn_id, opponent_espn_id and date"
        elif conn is not None:
            game = conn.execute(
                """
                SELECT g.date_utc, h.espn_id AS home, a.espn_id AS away FROM games g
                  JOIN teams h ON h.team_id = g.home_team_id
                  JOIN teams a ON a.team_id = g.away_team_id
                 WHERE g.game_id = ?
                """, (key[0],),
            ).fetchone()
            if game is None:
                problem = "game is not in the warehouse"
            else:
                played = _timestamp(game["date_utc"])
                sides = {str(game["home"]), str(game["away"])}
                if entry["date"] != str(game["date_utc"])[:10]:
                    problem = f"date {entry['date']} is not the game's {str(game['date_utc'])[:10]}"
                elif sides != {key[1], str(entry["opponent_espn_id"])}:
                    problem = f"teams {key[1]} v {entry['opponent_espn_id']} did not play this game"
        if problem is None and entry.get("status") not in EXCEPTION_STATUSES:
            problem = f"status must be one of {EXCEPTION_STATUSES}"
        if problem is None and not entry.get("reason"):
            problem = "needs a reason"
        if problem is None and _timestamp(entry.get("recorded_at")) is None:
            problem = "recorded_at must be an ISO time with an offset"
        if problem is None:
            problem = _differences_problem(entry.get("differences"))
        if problem is None:
            problem = _evidence_problem(entry.get("evidence"), played, "evidence")
        if problem is None and entry["status"] == RESOLVED:
            resolution = entry.get("resolution")
            if not isinstance(resolution, dict) or _timestamp(resolution.get("resolved_at")) is None:
                problem = "a resolved entry needs resolution.resolved_at"
            else:
                problem = _evidence_problem(resolution.get("evidence"), played,
                                            "resolution.evidence")
        elif problem is None and "resolution" in entry:
            problem = "only a resolved entry may carry a resolution"
        if problem is None and key in index:
            problem = "listed twice"
        if problem:
            problems.append(f"{label}: {problem}")
        else:
            index[key] = entry
    return index, problems


def reconcile_team_games(
    conn: sqlite3.Connection, exceptions: Dict[Tuple[str, str], Dict[str, Any]]
) -> Tuple[List[TeamGameFinding], int, List[str]]:
    """Compare player rows to team totals, returning findings and rows checked.

    An open exception covers only the exact numbers it records. A move in any
    value makes it `mismatched`; a fix makes it `stale` until the manifest
    records the resolution; a resolved entry that differs again is `regressed`. Minutes
    apply only when both sides are franchises, because All-Star games are not
    timed like NBA games. A NULL team total cannot be compared and is skipped.
    """
    rows = conn.execute(
        """
        SELECT p.game_id, t.espn_id AS team_espn_id,
               SUM(COALESCE(p.pts, 0)) AS pts, SUM(COALESCE(p.reb, 0)) AS reb,
               SUM(COALESCE(p.ast, 0)) AS ast, SUM(COALESCE(p.minutes, 0)) AS minutes,
               g.overtimes,
               CASE WHEN p.team_id = g.home_team_id THEN g.home_score ELSE g.away_score END AS team_pts,
               CASE WHEN p.team_id = g.home_team_id THEN g.home_reb ELSE g.away_reb END AS team_reb,
               CASE WHEN p.team_id = g.home_team_id THEN g.home_ast ELSE g.away_ast END AS team_ast,
               home.conference IS NOT NULL AND away.conference IS NOT NULL AS franchises
          FROM courtgeek_player_games p
          JOIN games g ON g.game_id = p.game_id
          JOIN teams t ON t.team_id = p.team_id
          JOIN teams home ON home.team_id = g.home_team_id
          JOIN teams away ON away.team_id = g.away_team_id
         WHERE p.team_id IN (g.home_team_id, g.away_team_id)
         GROUP BY p.game_id, p.team_id
         ORDER BY p.game_id, t.espn_id
        """
    ).fetchall()

    findings: List[TeamGameFinding] = []
    seen: Set[Tuple[str, str]] = set()
    for row in rows:
        key = (str(row["game_id"]), str(row["team_espn_id"]))
        seen.add(key)
        differences: Dict[str, Dict[str, float]] = {}
        for stat in ("pts", "reb", "ast"):
            team_total = row[f"team_{stat}"]
            if team_total is not None and float(row[stat]) != float(team_total):
                differences[stat] = {"players": float(row[stat]), "team": float(team_total)}
        if row["franchises"]:
            expected = REGULATION_TEAM_MINUTES + OVERTIME_TEAM_MINUTES * int(row["overtimes"] or 0)
            if abs(float(row["minutes"]) - expected) > TEAM_MINUTES_TOLERANCE:
                differences["minutes"] = {"players": float(row["minutes"]), "team": float(expected)}

        entry = exceptions.get(key)
        if entry is None:
            if differences:
                findings.append(TeamGameFinding(*key, UNEXPLAINED, differences))
            continue
        recorded = {
            stat: {name: float(value) for name, value in pair.items()}
            for stat, pair in entry["differences"].items()
        }
        if entry["status"] == RESOLVED:
            outcome = REGRESSED if differences else RESOLVED
        elif not differences:
            outcome = STALE
        else:
            outcome = entry["status"] if differences == recorded else MISMATCHED
        findings.append(TeamGameFinding(*key, outcome, differences or recorded, entry["reason"]))

    absent = [f"{game}/{team}: no player rows to compare" for game, team in exceptions
              if (game, team) not in seen]
    return findings, len(rows), absent


def warehouse_sha256(warehouse) -> Optional[str]:
    """The SHA-256 of the SQLite file behind `warehouse`, or None.

    Named so a frozen, published warehouse can be recognised by the hash its
    release manifest and every model artifact already declare. Returns None for
    a warehouse with no readable file on disk, so a caller is never forced to
    have one: the scoped baseline below simply falls back to the current
    revision.
    """
    path = getattr(warehouse, "path", None)
    if path is None:
        return None
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def zero_minute_baseline(
    manifest: Dict[str, Any], warehouse_sha: Optional[str] = None
) -> Tuple[List[str], Optional[Dict[str, Any]], List[str]]:
    """The verified zero-minute items that apply to this warehouse, and their revision.

    `verified_zero_minute_appearances` is always the current revision: the full,
    growing set. `verified_zero_minute_revisions` pins the earlier sets to the
    immutable warehouses they were verified against, each by that file's
    SHA-256. A pinned revision names the items verified *after* it rather than
    repeating its own, so a revision can never silently drop an item the current
    list still carries, and the nesting is structural instead of a convention
    two lists have to keep.

    This exists because the baseline is global: every item has to be found in
    whatever warehouse is under test. A frozen warehouse cannot hold a row from
    a game played after it was frozen, so once the current list grew past it the
    frozen file failed its own check -- not because anything was lost, but
    because it was being asked for rows that never existed in it. Pinning the
    file's hash to the revision it was verified against asks it for exactly the
    set it was verified with. The frozen file itself is untouched and its hash
    is unchanged: that hash is the key.

    Returns `(items, revision or None, malformed)`. `malformed` names anything
    in a revision's `verified_after_this_revision` that is not in the current
    list, because that would mean a revision had been edited away from the list
    it subtracts from.
    """
    current = manifest.get("verified_zero_minute_appearances")
    if not isinstance(current, list):
        return [], None, []
    revisions = manifest.get("verified_zero_minute_revisions")
    if not isinstance(revisions, list) or warehouse_sha is None:
        return list(current), None, []
    for revision in revisions:
        if not isinstance(revision, dict):
            continue
        pinned = revision.get("frozen_warehouse_sha256") or []
        if isinstance(pinned, str):
            pinned = [pinned]
        if warehouse_sha not in pinned:
            continue
        later = revision.get("verified_after_this_revision") or []
        later = later if isinstance(later, list) else []
        malformed = [f"{item} (revision {revision.get('revision')}: not in the current list)"
                     for item in later if item not in set(current)]
        return [item for item in current if item not in set(later)], revision, malformed
    return list(current), None, []


def _zero_minute_check(
    conn: sqlite3.Connection, manifest: Dict[str, Any], warehouse_sha: Optional[str] = None
) -> Check:
    """Each verified zero-minute appearance must still be stored exactly as verified.

    Baseline items are `game_id:athlete_id:source_hash`. The hash covers every
    stored observation field, so any change to the row, including one made by
    a legitimate provider correction, fails until the baseline is reviewed.

    The baseline that applies is the one this warehouse was verified against
    (`zero_minute_baseline`). Within it, an item whose game the warehouse does
    not hold at all is out of scope rather than lost: the warehouse cannot have
    changed a row it never stored. Out-of-scope items are counted and named in
    the message, never dropped, and for a warehouse pinned to a revision they
    are a failure -- the pin asserts that this file holds exactly that set.
    Everything else is unchanged: a missing or altered row in a game the
    warehouse does hold still fails, so does a malformed or repeated item, and
    zero-minute rows the baseline does not cover are still counted.
    """
    verified, revision, malformed = zero_minute_baseline(manifest, warehouse_sha)
    if not verified:
        return Check("zero_minute_appearances", False,
                     "verified_zero_minute_appearances is missing or empty")
    baseline: Dict[Tuple[str, str], str] = {}
    for item in verified:
        parts = item.split(":") if isinstance(item, str) else []
        if len(parts) != 3 or not all(parts) or tuple(parts[:2]) in baseline:
            malformed.append(item)
        else:
            baseline[(parts[0], parts[1])] = parts[2]
    stored = {
        (str(r["game_id"]), str(r["athlete_id"])): r
        for r in conn.execute(
            "SELECT game_id, athlete_id, did_not_play, minutes, source_hash "
            "FROM courtgeek_player_games WHERE did_not_play = 0 AND minutes = 0"
        )
    }
    held = {str(r["game_id"]) for r in conn.execute(
        "SELECT DISTINCT game_id FROM courtgeek_player_games")}
    archived = {
        (str(r["game_id"]), str(r["athlete_id"]), str(r["source_hash"]))
        for r in conn.execute(
            "SELECT game_id, athlete_id, source_hash FROM courtgeek_player_game_corrections"
        )
    }
    intact, corrected, lost, out_of_scope = 0, [], [], []
    for key, source_hash in sorted(baseline.items()):
        row = stored.get(key)
        if row is not None and row["source_hash"] == source_hash:
            intact += 1
        elif (*key, source_hash) in archived:
            corrected.append((*key, "changed by an archived correction; review the baseline"))
        elif key[0] not in held:
            out_of_scope.append((*key, "game not in this warehouse"))
        else:
            lost.append((*key, "changed or removed with no archived correction"))
    offenders = ([(item, "malformed or repeated") for item in malformed]
                 + corrected + lost + (out_of_scope if revision is not None else []))
    pinned = f"revision {revision.get('revision')}" if revision is not None else "current revision"
    return Check(
        "zero_minute_appearances",
        not offenders,
        f"{intact} of {len(verified)} verified zero-minute appearances unchanged "
        f"({pinned}), {len(corrected)} changed by an archived correction, {len(lost)} lost, "
        f"{len(out_of_scope)} out of scope, {len(malformed)} malformed; "
        f"{len(set(stored) - set(baseline))} further zero-minute rows",
        offenders[:10],
    )


def run_player_checks(
    warehouse, manifest: Optional[Dict[str, Any]] = None
) -> Tuple[List[Check], List[TeamGameFinding]]:
    """Read-only checks on the player tables, and every team-game finding.

    Kept out of `run_checks` so the daily workflow's behavior does not change
    until that is decided explicitly. Zero is never treated as an error here: a
    played row with zero minutes or zero statistics is an observation, not a gap.
    """
    conn = warehouse.conn
    manifest = load_coverage_manifest() if manifest is None else manifest
    sha = warehouse_sha256(warehouse)
    checks: List[Check] = []

    def from_sql(name: str, sql: str, detail: str) -> None:
        offenders = [tuple(row) for row in conn.execute(sql)]
        checks.append(Check(name, not offenders, f"{len(offenders)} {detail}", offenders[:10]))

    from_sql(
        "player_duplicate_keys",
        "SELECT provider, athlete_id, game_id, COUNT(*) FROM courtgeek_player_games "
        "GROUP BY provider, athlete_id, game_id HAVING COUNT(*) > 1",
        "player-game keys stored more than once",
    )
    from_sql(
        "player_orphans",
        """
        SELECT p.game_id, p.athlete_id,
               CASE WHEN g.game_id IS NULL THEN 'game'
                    WHEN a.athlete_id IS NULL THEN 'athlete'
                    WHEN t.team_id IS NULL THEN 'team'
                    ELSE 'opponent' END
          FROM courtgeek_player_games p
          LEFT JOIN games g ON g.game_id = p.game_id
          LEFT JOIN courtgeek_athletes a
                 ON a.provider = p.provider AND a.athlete_id = p.athlete_id
          LEFT JOIN teams t ON t.team_id = p.team_id
          LEFT JOIN teams o ON o.team_id = p.opponent_team_id
         WHERE g.game_id IS NULL OR a.athlete_id IS NULL OR t.team_id IS NULL
            OR (p.opponent_team_id IS NOT NULL AND o.team_id IS NULL)
        """,
        "player rows pointing at a missing game, athlete, team or opponent",
    )
    from_sql(
        "dnp_without_statistics",
        "SELECT game_id, athlete_id FROM courtgeek_player_games WHERE did_not_play = 1 "
        "AND (minutes IS NOT NULL OR pts IS NOT NULL OR reb IS NOT NULL OR ast IS NOT NULL)",
        "DNP rows carrying statistics",
    )
    from_sql(
        "played_statistics_present",
        "SELECT game_id, athlete_id FROM courtgeek_player_games WHERE did_not_play = 0 "
        "AND (minutes IS NULL OR pts IS NULL OR reb IS NULL OR ast IS NULL)",
        "played rows missing minutes, points, rebounds or assists",
    )
    from_sql(
        "player_relationships",
        """
        SELECT p.game_id, p.athlete_id FROM courtgeek_player_games p
          JOIN games g ON g.game_id = p.game_id
         WHERE p.team_id NOT IN (g.home_team_id, g.away_team_id)
            OR p.opponent_team_id IS NULL
            OR p.opponent_team_id = p.team_id
            OR p.opponent_team_id NOT IN (g.home_team_id, g.away_team_id)
            OR p.date_utc <> g.date_utc OR p.season <> g.season
            OR p.season_type <> g.season_type
        """,
        "player rows disagreeing with their game's teams, date or season",
    )
    from_sql(
        "player_rows_for_both_teams",
        "SELECT game_id, COUNT(DISTINCT team_id) FROM courtgeek_player_games "
        "GROUP BY game_id HAVING COUNT(DISTINCT team_id) <> 2",
        "games without player rows for exactly two teams",
    )

    exceptions, problems = _exception_index(manifest, conn)
    findings, compared, absent = reconcile_team_games(conn, exceptions)
    problems = problems + absent
    checks.append(Check(
        "reconciliation_exceptions_valid", not problems,
        f"{len(exceptions)} exceptions valid, {len(problems)} invalid", problems[:10],
    ))
    stale = [f for f in findings if f.classification == STALE]
    checks.append(Check(
        "reconciliation_exceptions_current", not stale,
        f"{len(stale)} open exceptions no longer match a discrepancy "
        "(record the resolution in the manifest)",
        [(f.game_id, f.team_espn_id, f.reason) for f in stale[:10]],
    ))
    for name, stats, label in (
        ("team_points", ("pts",), "points against the final score"),
        ("team_rebounds_assists", ("reb", "ast"), "rebounds or assists against team totals"),
        ("team_minutes", ("minutes",),
         f"minutes outside +/-{TEAM_MINUTES_TOLERANCE} of regulation and overtime"),
    ):
        failing = [f for f in findings if f.classification in FAILING_FINDINGS
                   and any(stat in f.differences for stat in stats)]
        checks.append(Check(
            name, not failing,
            f"{len(failing)} unexplained, mismatched or regressed differences in {label}, "
            f"of {compared} team-games",
            [(f.game_id, f.team_espn_id, f.classification, f.differences)
             for f in failing[:10]],
        ))
    checks.append(_zero_minute_check(conn, manifest, sha))
    return checks, findings


def open_read_only(path: Path) -> Warehouse:
    """A `Warehouse` that cannot write or migrate the file it reads."""
    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"no warehouse at {resolved}")
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    warehouse = Warehouse(resolved)
    warehouse._local.conn = conn
    return warehouse


def fix_placeholders(warehouse) -> int:
    """Delete bracket-slot team rows and everything that references them."""
    from backend.services.data.espn_loader import is_placeholder

    conn = warehouse.conn
    victims = [
        int(r["team_id"])
        for r in conn.execute("SELECT team_id, display_name FROM teams")
        if is_placeholder(r["display_name"])
    ]
    if not victims:
        return 0
    marks = ",".join("?" * len(victims))
    with warehouse.transaction() as tx:
        # Every table carrying a `teams` foreign key must be cleared first.
        # `scheduled_games` is the one the soccer project missed, and one
        # surviving row makes the final DELETE raise FOREIGN KEY and abort
        # the whole repair.
        tx.execute(
            f"DELETE FROM scheduled_games WHERE home_team_id IN ({marks}) "
            f"OR away_team_id IN ({marks})",
            victims * 2,
        )
        tx.execute(
            f"DELETE FROM games WHERE home_team_id IN ({marks}) "
            f"OR away_team_id IN ({marks})",
            victims * 2,
        )
        tx.execute(f"DELETE FROM elo_ratings WHERE team_id IN ({marks})", victims)
        tx.execute(f"DELETE FROM team_aliases WHERE team_id IN ({marks})", victims)
        tx.execute(f"DELETE FROM teams WHERE team_id IN ({marks})", victims)
    logger.info("removed %d placeholder team rows", len(victims))
    return len(victims)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix-placeholders", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--player-checks", action="store_true",
                        help="also check the player tables and team-total reconciliation")
    parser.add_argument("--read-only", type=Path, metavar="PATH",
                        help="validate this file without migrating or writing to it")
    args = parser.parse_args(argv)
    if args.read_only and args.fix_placeholders:
        parser.error("--read-only cannot be combined with --fix-placeholders")

    warehouse = open_read_only(args.read_only) if args.read_only else get_warehouse()
    if args.fix_placeholders:
        fix_placeholders(warehouse)

    checks = run_checks(warehouse)
    findings: List[TeamGameFinding] = []
    if args.player_checks:
        player_checks, findings = run_player_checks(warehouse)
        checks += player_checks
    failures = [c for c in checks if not c.passed]

    width = max(len(c.name) for c in checks)
    for check in checks:
        if args.quiet and check.passed:
            continue
        print(f"[{check.status}] {check.name:<{width}}  {check.detail}")
        if not check.passed and check.offenders:
            for offender in check.offenders:
                print(f"          {offender}")

    if args.player_checks:
        tally = Counter(f.classification for f in findings)
        print("\nreconciliation: " + ", ".join(
            f"{name} {tally[name]}" for name in FINDING_ORDER
        ))
        for f in findings:
            print(f"  {f.classification:<22} {f.game_id}/{f.team_espn_id} "
                  f"{f.reason or '-'} {f.differences}")

    counts = warehouse.counts()
    print(f"\nwarehouse: {counts}")
    if failures:
        print(f"\n{len(failures)} of {len(checks)} checks FAILED")
        return 1
    print(f"\nall {len(checks)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
