"""Publish sportsbook player-prop lines from The Odds API.

    ODDS_API_KEY=... python3 -m backend.scripts.build_player_props
    python3 -m backend.scripts.build_player_props --max-events 3 --dry-run

Writes `backend/data/courtgeek/player_props.json`: Over/Under prices for
`player_points`, `player_rebounds` and `player_assists`, keyed by ESPN athlete
id, for upcoming games CourtGeek already publishes a forecast for. The site
reads the file at render time; the API key never leaves this process.

**Only verified matches are published.**

* An Odds API event joins a CourtGeek game only when the two team names
  match exactly (through a fixed alias table) and exactly one published game
  with those teams tips within 36 hours of the event. Anything else is
  dropped and counted.
* A player joins an ESPN athlete only when their normalised name matches
  exactly one athlete on the current roster index of one of the event's two
  teams. No fuzzy matching: "Lu Dort" for "Luguentz Dort" is rejected and
  counted, never guessed.
* A price is published only as a pair: exactly one Over and one Under for the
  same bookmaker, player, market and exact line. A lone side or a duplicate
  is dropped.

**Requests are rationed to the monthly budget.** The events list is free;
each event's odds call costs one credit per market (three). Only games on the
Eastern-date slate the site will show (`--slate-date`, default today ET) are
requested, earliest tip-off first. The number of events is capped by
`paced_events`: the credits the API reports remaining, less a reserve, spread
evenly over the days left in the calendar month at one run per day. A file
younger than `--max-age-minutes` for the same slate is reused without any
request, and a 401/429 ends the run. With nothing fetched, the previous file
is left exactly as it was.

Nothing here feeds a forecast, and no price is derived or adjusted.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import unicodedata
import calendar
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
# httpx logs full request URLs, which carry the API key as a query parameter.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("build_player_props")

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "backend" / "data" / "courtgeek" / "player_props.json"
ROSTER = ROOT / "backend" / "data" / "courtgeek" / "roster_index.json"
FORECASTS = ROOT / "backend" / "data" / "predictions" / "game_forecasts.json"
API = "https://api.the-odds-api.com/v4/sports/basketball_nba"
SOURCE = "the-odds-api:v4"
SCHEMA_VERSION = 1
MARKETS = ("player_points", "player_rebounds", "player_assists")
MATCH_WINDOW = timedelta(hours=36)
EASTERN = ZoneInfo("America/New_York")
CREDITS_PER_EVENT = len(MARKETS)
#: Odds API team name -> the name CourtGeek's forecasts publish.
TEAM_ALIASES = {"Los Angeles Clippers": "LA Clippers"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


class QuotaExhausted(Exception):
    pass


def eastern_day(moment: datetime) -> str:
    return moment.astimezone(EASTERN).strftime("%Y-%m-%d")


def nba_day(moment: datetime) -> str:
    """The site's slate day: the Eastern date one hour earlier (1:00 AM ET switch)."""
    return eastern_day(moment - timedelta(hours=1))


def paced_events(remaining: Optional[int], reserve: int, now: datetime) -> int:
    """Events this run may request so one run a day lasts to month end."""
    if remaining is None:
        return 0
    local = now.astimezone(EASTERN)
    days_left = calendar.monthrange(local.year, local.month)[1] - local.day + 1
    return max(0, (remaining - reserve) // (CREDITS_PER_EVENT * days_left))


def norm_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    words = re.sub(r"[^a-z0-9 ]", "", text.replace("-", " ")).split()
    return " ".join(w for w in words if w not in SUFFIXES)


def parse_time(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def match_event(event: Dict[str, Any], games: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The one published game this event is, or None."""
    home = TEAM_ALIASES.get(event.get("home_team"), event.get("home_team"))
    away = TEAM_ALIASES.get(event.get("away_team"), event.get("away_team"))
    tip = parse_time(event.get("commence_time"))
    if not tip:
        return None
    hits = [g for g in games if g["home"]["name"] == home and g["away"]["name"] == away
            and (when := parse_time(g.get("date_utc"))) and abs(when - tip) <= MATCH_WINDOW]
    return hits[0] if len(hits) == 1 else None


def roster_lookup(roster: Dict[str, Any], teams: Sequence[str]) -> Dict[str, List[str]]:
    fields = roster["fields"]
    i_id, i_name, i_team = fields.index("athlete_id"), fields.index("name"), fields.index("team_abbreviation")
    out: Dict[str, List[str]] = {}
    for row in roster["players"]:
        if row[i_team] in teams:
            out.setdefault(norm_name(row[i_name]), []).append(row[i_id])
    return out


def pair_props(payload: Dict[str, Any], lookup: Dict[str, List[str]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Exact Over/Under pairs for verified players; counts of what was dropped."""
    dropped = {"unmatched_players": 0, "unpaired_prices": 0}
    unmatched: set = set()
    rows: List[Dict[str, Any]] = []
    for book in payload.get("bookmakers") or []:
        for market in book.get("markets") or []:
            if market.get("key") not in MARKETS:
                continue
            sides: Dict[Tuple[str, float], Dict[str, List[Any]]] = {}
            for o in market.get("outcomes") or []:
                name, point, price = o.get("description"), o.get("point"), o.get("price")
                if not isinstance(name, str) or not isinstance(point, (int, float)) or not isinstance(price, (int, float)) \
                        or o.get("name") not in ("Over", "Under"):
                    dropped["unpaired_prices"] += 1
                    continue
                sides.setdefault((name, float(point)), {"Over": [], "Under": []})[o["name"]].append(price)
            for (name, point), side in sides.items():
                ids = lookup.get(norm_name(name), [])
                if len(ids) != 1:
                    unmatched.add(name)
                    continue
                if len(side["Over"]) != 1 or len(side["Under"]) != 1:
                    dropped["unpaired_prices"] += 1
                    continue
                rows.append({
                    "athlete_id": ids[0], "market": market["key"], "bookmaker": book.get("title") or book.get("key"),
                    "bookmaker_key": book.get("key"), "line": point, "over": side["Over"][0], "under": side["Under"][0],
                    "last_update": market.get("last_update") or book.get("last_update"),
                })
    dropped["unmatched_players"] = len(unmatched)
    return rows, dropped


def build(games: List[Dict[str, Any]], roster: Dict[str, Any], events: List[Dict[str, Any]],
          fetch_odds: Callable[[str], Optional[Dict[str, Any]]], now: datetime, max_events: int,
          slate_day: Optional[str] = None, skip_game_ids: frozenset = frozenset()) -> Dict[str, Any]:
    out_games: List[Dict[str, Any]] = []
    props: Dict[str, List[Dict[str, Any]]] = {}
    totals = {"unmatched_events": 0, "unmatched_players": 0, "unpaired_prices": 0, "provider_errors": 0}
    status = "ok"
    upcoming = sorted((e for e in events if (t := parse_time(e.get("commence_time"))) and t > now
                       and (slate_day is None or eastern_day(t) == slate_day)),
                      key=lambda e: (e["commence_time"], e["id"]))
    skipped_budget = 0
    for event in upcoming:
        game = match_event(event, games)
        if not game:
            totals["unmatched_events"] += 1
            continue
        if game["game_id"] in skip_game_ids:
            continue
        if len(out_games) + totals["provider_errors"] >= max_events:
            skipped_budget += 1
            continue
        try:
            payload = fetch_odds(event["id"])
        except QuotaExhausted:
            status = "quota_exhausted"
            break
        if payload is None:
            totals["provider_errors"] += 1
            continue
        lookup = roster_lookup(roster, (game["home"]["abbreviation"], game["away"]["abbreviation"]))
        rows, dropped = pair_props(payload, lookup)
        for key in ("unmatched_players", "unpaired_prices"):
            totals[key] += dropped[key]
        out_games.append({"game_id": game["game_id"], "event_id": event["id"], "commence_time": event["commence_time"],
                          "home": game["home"]["abbreviation"], "away": game["away"]["abbreviation"], "props": len(rows)})
        for row in rows:
            props.setdefault(row.pop("athlete_id"), []).append({"game_id": game["game_id"], **row})
    return {"schema_version": SCHEMA_VERSION, "source": SOURCE, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": status, "slate_date": slate_day, "events_requested": len(out_games) + totals["provider_errors"], "skipped_for_budget": skipped_budget, "markets": list(MARKETS), "games": out_games, "dropped": totals, "players": props}


class Client:
    def __init__(self, key: str, min_remaining: int, http: Optional[httpx.Client] = None):
        self.key, self.min_remaining = key, min_remaining
        self.http = http or httpx.Client(timeout=15)
        self.remaining: Optional[int] = None

    def get(self, path: str, **params: str) -> Any:
        if self.remaining is not None and self.remaining <= self.min_remaining:
            raise QuotaExhausted()
        response = self.http.get(f"{API}{path}", params={"apiKey": self.key, **params})
        if response.status_code in (401, 429):
            raise QuotaExhausted()
        response.raise_for_status()
        try:
            self.remaining = int(response.headers.get("x-requests-remaining", ""))
        except ValueError:
            pass
        return response.json()

    def events(self) -> List[Dict[str, Any]]:
        return self.get("/events")

    def odds(self, event_id: str) -> Dict[str, Any]:
        return self.get(f"/events/{event_id}/odds", regions="us", markets=",".join(MARKETS), oddsFormat="american")


def fresh(path: Path, now: datetime, max_age: timedelta, slate_day: Optional[str] = None) -> bool:
    try:
        current = json.loads(path.read_text())
        stamp = parse_time(current.get("generated_at"))
    except (OSError, json.JSONDecodeError, AttributeError):
        return False
    same_slate = slate_day is None or current.get("slate_date") == slate_day
    return bool(stamp) and same_slate and now - stamp < max_age


def merge(current: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """Add newly fetched games to today's file; existing games keep their rows."""
    players = {k: list(v) for k, v in current.get("players", {}).items()}
    for athlete, rows in new["players"].items():
        players.setdefault(athlete, []).extend(rows)
    dropped = {k: current.get("dropped", {}).get(k, 0) + v for k, v in new["dropped"].items()}
    return {**new, "games": sorted(current.get("games", []) + new["games"], key=lambda g: (g["commence_time"], g["game_id"])),
            "players": players, "dropped": dropped,
            "events_requested": current.get("events_requested", len(current.get("games", []))) + new["events_requested"]}


def publish(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-events", type=int, default=15, help="hard ceiling; the budget usually binds first")
    parser.add_argument("--slate-date", help="Eastern date YYYY-MM-DD; default the NBA day (1:00 AM ET switch)")
    parser.add_argument("--fill-missing", action="store_true",
                        help="request only slate games missing from today's file and merge them in, "
                             "within what is left of today's paced allowance")
    parser.add_argument("--reserve", type=int, default=30, help="credits never spent by scheduled runs")
    parser.add_argument("--max-age-minutes", type=int, default=60)
    parser.add_argument("--min-remaining", type=int, default=20)
    args = parser.parse_args(argv)

    key = os.environ.get("ODDS_API_KEY")
    if not key:
        logger.error("ODDS_API_KEY is not set; the published file is unchanged")
        return 1
    out, now = Path(args.out), datetime.now(timezone.utc)
    slate_day = args.slate_date or nba_day(now)
    current = None
    if args.fill_missing:
        try:
            current = json.loads(out.read_text())
        except (OSError, json.JSONDecodeError):
            current = None
        if not current or current.get("slate_date") != slate_day or current.get("schema_version") != SCHEMA_VERSION:
            current = None  # another day's file is never merged into; a full run replaces it
    if current is None and fresh(out, now, timedelta(minutes=args.max_age_minutes), slate_day):
        logger.info("published props are under %d minutes old; no request made", args.max_age_minutes)
        return 0
    games = json.loads(FORECASTS.read_text())["games"]
    roster = json.loads(ROSTER.read_text())
    client = Client(key, args.min_remaining)
    try:
        events = client.events()
    except (QuotaExhausted, httpx.HTTPError) as error:
        logger.error("events request failed (%s); the published file is unchanged", type(error).__name__)
        return 1

    def fetch(event_id: str) -> Optional[Dict[str, Any]]:
        try:
            return client.odds(event_id)
        except (httpx.HTTPError, ValueError):
            return None

    reserve = max(args.reserve, args.min_remaining)
    spent = current.get("events_requested", len(current.get("games", []))) if current else 0
    # Today's allowance is computed as if today's earlier requests had not been
    # made, then reduced by them, so extra runs never raise the daily spend.
    remaining = None if client.remaining is None else client.remaining + spent * CREDITS_PER_EVENT
    budget = max(0, min(args.max_events, paced_events(remaining, reserve, now)) - spent)
    skip = frozenset(g["game_id"] for g in current.get("games", [])) if current else frozenset()
    logger.info("slate %s: budget allows %d event(s) of %d credits%s", slate_day, budget, CREDITS_PER_EVENT,
                f" after {spent} already requested today; {len(skip)} game(s) already published" if current else "")
    payload = build(games, roster, events, fetch, now, budget, slate_day, skip)
    if not payload["games"]:
        logger.warning("no odds fetched (status %s, %s skipped for budget); the published file is unchanged",
                       payload["status"], payload["skipped_for_budget"])
        return 0
    if current:
        payload = merge(current, payload)
    payload["quota_remaining"] = client.remaining
    logger.info("%d games, %d players, dropped %s, quota remaining %s",
                len(payload["games"]), len(payload["players"]), payload["dropped"], client.remaining)
    if not args.dry_run:
        if out.resolve() == OUT.resolve():
            from backend.scripts.archive_prop_lines import archive_lines
            try:
                archive_lines(payload, out.parent / 'prop_line_archive', datetime.now(timezone.utc))
            except (OSError, ValueError, KeyError, TypeError):
                logger.exception('Prop-line archive failed; live props will still publish')
        publish(out, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
