"""Publish the CourtGeek MVP Watchlist.

    python3 -m backend.scripts.build_mvp_watchlist
    python3 -m backend.scripts.build_mvp_watchlist --dry-run --warehouse PATH

Writes `backend/data/courtgeek/mvp_watchlist.json`: five players ranked from this
season's observed box scores and team results. It is an editorial statistical
list, not an NBA vote and not a prediction, and nothing here feeds a forecast.

**Averages come from every game, not the published L10 window.** Only the
warehouse holds a whole season, opened read-only through `ReadOnlySource`.

**What counts.** Current season, regular season, completed games, not DNP, with
positive minutes and PTS, REB and AST all published, minus audited retractions.
A player must be on the current roster index, and the team and record used are
that roster team's.

**Eligibility.** At least `MIN_GAMES` games and `MIN_TEAM_SHARE` of the team's
completed games, so one big night cannot qualify.

**Score.** (PTS + REB + AST per game) x (0.75 + 0.5 x team win percentage). A
.500 team is neutral. Ties go to higher PTS, then the lower athlete ID.

**It refuses rather than guesses.** A completed game with no player rows would
understate averages, so it refuses, leaving the published file untouched. Fewer
than five eligible players publishes an honest empty list only when there is no
valid list for this season to keep. An unchanged list is not rewritten.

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
ARTIFACT_SCHEMA_VERSION = 1
SOURCE = "espn:summary via CourtGeek warehouse; espn:team-roster"
REGULAR_SEASON = 2
MIN_GAMES = 5
MIN_TEAM_SHARE = 0.6
WATCHLIST_SIZE = 5


class PublicationRefused(RuntimeError):
    """This run cannot be trusted over what is published."""


def load_roster(path: Path, season: int) -> Dict[str, Dict[str, str]]:
    try:
        payload = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise PublicationRefused(f"roster index unreadable: {exc}") from exc
    if payload.get("season") != season:
        raise PublicationRefused(f"roster index season {payload.get('season')}, expected {season}")
    fields = payload["fields"]
    rows = [dict(zip(fields, row)) for row in payload["players"]]
    return {row["athlete_id"]: row for row in rows}


def build(conn, roster: Dict[str, Dict[str, str]], season: int, retracted=frozenset(),
          now: Optional[datetime] = None) -> Dict[str, Any]:
    games = conn.execute(
        "SELECT g.game_id, g.date_utc, h.espn_id, a.espn_id, g.home_score, g.away_score FROM games g "
        "JOIN teams h ON h.team_id = g.home_team_id JOIN teams a ON a.team_id = g.away_team_id "
        "WHERE g.season = ? AND g.season_type = ?", (season, REGULAR_SEASON)).fetchall()
    franchise_ids = {row["team_espn_id"] for row in roster.values()}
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

    lines: Dict[str, List[tuple]] = defaultdict(list)
    for provider, athlete, game, minutes, pts, reb, ast, dnp in rows:
        if provider != "espn" or dnp or (f"{provider}:{athlete}", game) in retracted:
            continue
        if not minutes or minutes <= 0 or None in (pts, reb, ast):
            continue
        lines[athlete].append((pts, reb, ast))

    ranked = []
    for athlete, played in lines.items():
        member = roster.get(athlete)
        if not member:
            continue
        team = member["team_espn_id"]
        team_games = wins[team] + losses[team]
        if not team_games or len(played) < MIN_GAMES or len(played) < math.ceil(MIN_TEAM_SHARE * team_games):
            continue
        count = len(played)
        pts, reb, ast = (sum(line[i] for line in played) / count for i in range(3))
        score = (pts + reb + ast) * (0.75 + 0.5 * wins[team] / team_games)
        ranked.append((score, pts, athlete, member, count, reb, ast, team))
    ranked.sort(key=lambda r: (-r[0], -r[1], int(r[2])))

    contenders = [{
        "rank": rank, "athlete_id": athlete, "name": member["name"],
        "team_abbreviation": member["team_abbreviation"], "team_espn_id": team,
        "games_played": count, "pts": round(pts, 1), "reb": round(reb, 1), "ast": round(ast, 1),
        "team_wins": wins[team], "team_losses": losses[team], "score": round(score, 2),
    } for rank, (score, pts, athlete, member, count, reb, ast, team) in enumerate(ranked[:WATCHLIST_SIZE], 1)]
    enough = len(contenders) == WATCHLIST_SIZE
    return {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "status": "ok" if enough else "insufficient_data",
        "season": season,
        "source": SOURCE,
        "as_of": max((g[1] for g in games), default=None),
        "generated_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "completed_games": len(games),
        "eligible_players": len(ranked),
        "min_games": MIN_GAMES,
        "min_team_share": MIN_TEAM_SHARE,
        "contenders": contenders if enough else [],
    }


def validate(payload: Dict[str, Any]) -> None:
    contenders = payload.get("contenders")
    if payload.get("schema_version") != ARTIFACT_SCHEMA_VERSION or not isinstance(contenders, list):
        raise PublicationRefused("contract mismatch")
    if payload.get("status") == "insufficient_data":
        if contenders:
            raise PublicationRefused("insufficient list carries names")
        return
    if payload.get("status") != "ok" or len(contenders) != WATCHLIST_SIZE:
        raise PublicationRefused("a watchlist needs exactly five players")
    if len({c["athlete_id"] for c in contenders}) != WATCHLIST_SIZE or [c["rank"] for c in contenders] != [1, 2, 3, 4, 5]:
        raise PublicationRefused("duplicate player or broken ranks")
    for c in contenders:
        if not str(c["athlete_id"]).isdigit() or c["games_played"] < payload["min_games"]:
            raise PublicationRefused(f"invalid contender {c['athlete_id']}")
        if "headshot_url" in c:
            raise PublicationRefused("athlete images need verified permission, not a URL here")


def publish(path: Path, payload: Dict[str, Any]) -> bool:
    """True if written. Keeps a same-season list over an insufficient one."""
    validate(payload)
    try:
        current = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        current = None
    if current and current.get("status") == "ok" and current.get("season") == payload["season"] and payload["status"] != "ok":
        raise PublicationRefused("this run has too few eligible players; keeping the published list")
    semantic = lambda p: {k: v for k, v in p.items() if k != "generated_at"}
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
    parser.add_argument("--warehouse", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        season = current_season()
        roster = load_roster(Path(args.roster), season)
        source = ReadOnlySource.open(Path(args.warehouse) if args.warehouse else None)
        try:
            payload = build(source.conn, roster, season, retracted_observations(source))
        finally:
            source.close()
        validate(payload)
        if args.dry_run:
            logger.info("dry run: %s", json.dumps(payload["contenders"]))
            return 0
        written = publish(Path(args.out), payload)
    except (PublicationRefused, SourceUnreadable) as exc:
        logger.error("watchlist refused, published file unchanged: %s", exc)
        return 1
    logger.info("%s: %s, %d eligible", "published" if written else "unchanged", payload["status"], payload["eligible_players"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
