"""Publish the CourtGeek MVP Watchlist.

    python3 -m backend.scripts.build_mvp_watchlist
    python3 -m backend.scripts.build_mvp_watchlist --dry-run --warehouse PATH

Writes `backend/data/courtgeek/mvp_watchlist.json`. Two sources stay separate:

**Who and in what order** comes only from `mvp_expert_ranking.json`, a hand-
verified copy of ESPN's dated preseason expert forecast. Nothing computed here
can add, drop or reorder a candidate, and the workflow never fetches the article.
It is an expert forecast, not an NBA vote and not a live ranking.

**The statistics** are this season's observed box scores, read from the warehouse
through `ReadOnlySource`. Regular season, completed games, not DNP, positive
minutes, PTS, REB and AST all published, minus audited retractions. A candidate
with no such game stays on the list with `games_played` 0 and null averages.

**Identity.** Rows are found by ESPN athlete ID, so a trade keeps a player's
season. Team and record come from the current roster index; a candidate missing
from it stays listed with a null team. A roster name that disagrees with the
ranking's name for an ID refuses, because the ID would then be wrong.

**It refuses rather than guesses**, leaving the published file untouched: a
completed game with no player rows, a ranking for another season, or fewer
completed games than already published. An unchanged list is not rewritten.

**No image URLs.** Public access to a provider's CDN is not permission to reuse
its athlete photographs, so none is built or stored here. Images go through
`permittedAthleteImage` in the frontend.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from backend.scripts.build_player_history import ReadOnlySource, SourceUnreadable, retracted_observations
from backend.services.espn.client import current_season

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
logger = logging.getLogger("build_mvp_watchlist")

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "backend" / "data" / "courtgeek" / "mvp_watchlist.json"
ROSTER = ROOT / "backend" / "data" / "courtgeek" / "roster_index.json"
RANKING = ROOT / "backend" / "data" / "courtgeek" / "mvp_expert_ranking.json"
ARTIFACT_SCHEMA_VERSION = 2
STATISTICS_SOURCE = "espn:summary via CourtGeek warehouse"
ROSTER_SOURCE = "espn:team-roster"
REGULAR_SEASON = 2
WATCHLIST_SIZE = 5


class PublicationRefused(RuntimeError):
    """This run cannot be trusted over what is published."""


def one_decimal(value: float) -> float:
    """Half up, as ESPN displays it: 34 rebounds in 8 games is 4.3. `round` gives 4.2."""
    return math.floor(value * 10 + 0.5 + 1e-9) / 10


def load_ranking(path: Path, season: int) -> Dict[str, Any]:
    try:
        ranking = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise PublicationRefused(f"expert ranking unreadable: {exc}") from exc
    if ranking.get("season") != season:
        raise PublicationRefused(f"expert ranking is for season {ranking.get('season')}, expected {season}")
    candidates = ranking.get("candidates") or []
    if ([c.get("rank") for c in candidates] != list(range(1, WATCHLIST_SIZE + 1))
            or len({c.get("athlete_id") for c in candidates}) != WATCHLIST_SIZE
            or not all(str(c.get("athlete_id")).isdigit() and c.get("name") for c in candidates)):
        raise PublicationRefused("expert ranking needs five unique, ordered candidates")
    if not all(ranking.get(k) for k in ("publisher", "url", "published_on", "points_label")):
        raise PublicationRefused("expert ranking is missing its source")
    return ranking


def load_roster(path: Path, season: int) -> Dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise PublicationRefused(f"roster index unreadable: {exc}") from exc
    if payload.get("season") != season:
        raise PublicationRefused(f"roster index season {payload.get('season')}, expected {season}")
    fields = payload["fields"]
    rows = [dict(zip(fields, row)) for row in payload["players"]]
    return {"retrieved_at": payload.get("retrieved_at"), "players": {row["athlete_id"]: row for row in rows}}


def build(conn, roster: Dict[str, Any], ranking: Dict[str, Any], season: int, retracted=frozenset(),
          now: Optional[datetime] = None) -> Dict[str, Any]:
    players = roster["players"]
    games = conn.execute(
        "SELECT g.game_id, g.date_utc, h.espn_id, a.espn_id, g.home_score, g.away_score FROM games g "
        "JOIN teams h ON h.team_id = g.home_team_id JOIN teams a ON a.team_id = g.away_team_id "
        "WHERE g.season = ? AND g.season_type = ? AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL",
        (season, REGULAR_SEASON)).fetchall()
    franchise_ids = {row["team_espn_id"] for row in players.values()}
    games = [g for g in games if g[2] in franchise_ids and g[3] in franchise_ids]
    wins: Dict[str, int] = defaultdict(int)
    losses: Dict[str, int] = defaultdict(int)
    for _, _, home, away, home_score, away_score in games:
        winner, loser = (home, away) if home_score > away_score else (away, home)
        wins[winner] += 1
        losses[loser] += 1

    rows = conn.execute(
        "SELECT p.provider, p.athlete_id, p.game_id, p.minutes, p.pts, p.reb, p.ast, p.did_not_play "
        "FROM courtgeek_player_games p JOIN games g ON g.game_id = p.game_id "
        "WHERE p.season = ? AND p.season_type = ?", (season, REGULAR_SEASON)).fetchall()
    with_rows = {row[2] for row in rows}
    missing = [g[0] for g in games if g[0] not in with_rows]
    if missing:
        raise PublicationRefused(f"{len(missing)} completed games have no player rows, e.g. {missing[:3]}")

    date_of = {g[0]: g[1] for g in games}
    lines: Dict[str, List[tuple]] = defaultdict(list)
    for provider, athlete, game, minutes, pts, reb, ast, dnp in rows:
        if provider != "espn" or dnp or (f"{provider}:{athlete}", game) in retracted or game not in date_of:
            continue
        if not minutes or minutes <= 0 or None in (pts, reb, ast):
            continue
        lines[athlete].append((pts, reb, ast, date_of[game]))

    contenders = []
    for candidate in ranking["candidates"]:
        athlete = candidate["athlete_id"]
        member = players.get(athlete)
        if member and member["name"] != candidate["name"]:
            raise PublicationRefused(f"athlete {athlete} is {member['name']} on the roster, {candidate['name']} in the ranking")
        team = member["team_espn_id"] if member else None
        played = lines.get(athlete, [])
        count = len(played)
        averages = [one_decimal(sum(line[i] for line in played) / count) if count else None for i in range(3)]
        contenders.append({
            "rank": candidate["rank"], "athlete_id": athlete, "name": candidate["name"],
            "expert_points": candidate["expert_points"],
            "team_abbreviation": member["team_abbreviation"] if member else None, "team_espn_id": team,
            "games_played": count, "pts": averages[0], "reb": averages[1], "ast": averages[2],
            "last_game": max((line[3] for line in played), default=None),
            "team_wins": wins[team] if team else None, "team_losses": losses[team] if team else None,
        })
    return {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "season": season,
        "ranking_source": {k: ranking[k] for k in ("publisher", "title", "url", "published_on", "points_label")},
        "statistics_source": STATISTICS_SOURCE,
        "roster_source": ROSTER_SOURCE,
        "roster_retrieved_at": roster["retrieved_at"],
        "as_of": max((g[1] for g in games), default=None),
        "generated_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "completed_games": len(games),
        "contenders": contenders,
    }


def validate(payload: Dict[str, Any], ranking: Optional[Dict[str, Any]] = None) -> None:
    contenders = payload.get("contenders")
    if payload.get("schema_version") != ARTIFACT_SCHEMA_VERSION or not isinstance(contenders, list):
        raise PublicationRefused("contract mismatch")
    if len(contenders) != WATCHLIST_SIZE or [c["rank"] for c in contenders] != [1, 2, 3, 4, 5]:
        raise PublicationRefused("a watchlist needs exactly five ranked players")
    if len({c["athlete_id"] for c in contenders}) != WATCHLIST_SIZE:
        raise PublicationRefused("duplicate player")
    if not (payload.get("ranking_source") or {}).get("url"):
        raise PublicationRefused("ranking source missing")
    if ranking and [(c["athlete_id"], c["expert_points"]) for c in contenders] != [
            (c["athlete_id"], c["expert_points"]) for c in ranking["candidates"]]:
        raise PublicationRefused("candidates differ from the expert ranking")
    for c in contenders:
        has_stats = [c["pts"], c["reb"], c["ast"]]
        if not str(c["athlete_id"]).isdigit() or "headshot_url" in c:
            raise PublicationRefused(f"invalid contender {c['athlete_id']}")
        if (c["games_played"] > 0) != all(v is not None for v in has_stats) or (
                c["games_played"] == 0 and any(v is not None for v in has_stats)):
            raise PublicationRefused(f"statistics do not match games played for {c['athlete_id']}")


def publish(path: Path, payload: Dict[str, Any]) -> bool:
    """True if written. A same-season run that knows fewer games cannot replace the list."""
    validate(payload)
    try:
        current = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        current = None
    if (current and current.get("season") == payload["season"]
            and (current.get("completed_games") or 0) > payload["completed_games"]):
        raise PublicationRefused("this run knows fewer completed games than the published list")
    semantic = lambda p: {k: v for k, v in p.items() if k not in ("generated_at", "roster_retrieved_at")}
    if current is not None and semantic(current) == semantic(payload):
        return False
    tmp = Path(path).with_suffix(".json.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
        validate(json.loads(tmp.read_text()))
        tmp.replace(path)
    finally:
        if tmp.exists():
            os.unlink(tmp)
    return True


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--roster", default=str(ROSTER))
    parser.add_argument("--ranking", default=str(RANKING))
    parser.add_argument("--warehouse", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        season = current_season()
        roster = load_roster(Path(args.roster), season)
        ranking = load_ranking(Path(args.ranking), season)
        source = ReadOnlySource.open(Path(args.warehouse) if args.warehouse else None)
        try:
            payload = build(source.conn, roster, ranking, season, retracted_observations(source))
        finally:
            source.close()
        validate(payload, ranking)
        if args.dry_run:
            logger.info("dry run: %s", json.dumps(payload["contenders"]))
            return 0
        written = publish(Path(args.out), payload)
    except (PublicationRefused, SourceUnreadable) as exc:
        logger.error("watchlist refused, published file unchanged: %s", exc)
        return 1
    logger.info("%s: through %s", "published" if written else "unchanged", payload["as_of"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
