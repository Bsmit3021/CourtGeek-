"""Publish which NBA slate the site shows, switching at 1:00 AM Eastern.

    python3 -m backend.scripts.publish_slate            # write if changed
    python3 -m backend.scripts.publish_slate --check    # exit 1 if behind

Writes `backend/data/courtgeek/slate.json`: the current NBA day, the slate
day (the first published game day on or after it) and that day's game ids,
read from the committed forecast file. Nothing is fetched.

**Idempotent.** The file holds no timestamp, so it changes exactly once per
NBA day (or when that day's published games change). A rerun the same day
writes nothing, commits nothing and triggers no deploy. The first run after
1:00 AM ET changes it, and that commit's push rebuilds Today and Games,
which select their slate by the same rule at build time (`src/lib/slate.ts`).

**The NBA day** is the Eastern date one real hour earlier, so the previous
evening's slate stays current until 1:00 AM and daylight-saving nights
switch at the first 1:00 AM (see `nba_day`).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
logger = logging.getLogger("publish_slate")

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "backend" / "data" / "courtgeek" / "slate.json"
FORECASTS = ROOT / "backend" / "data" / "predictions" / "game_forecasts.json"
EASTERN = ZoneInfo("America/New_York")
DAY_STARTS_AT_HOUR = 1
SCHEMA_VERSION = 1


def eastern_day(moment: datetime) -> str:
    return moment.astimezone(EASTERN).strftime("%Y-%m-%d")


def nba_day(now: datetime) -> str:
    """The Eastern date of `now` minus one hour: the day switches at 1:00 AM ET."""
    return eastern_day(now - timedelta(hours=DAY_STARTS_AT_HOUR))


def slate(games: Sequence[Dict[str, Any]], now: datetime) -> Dict[str, Any]:
    today = nba_day(now)
    by_day: Dict[str, List[str]] = {}
    for game in games:
        moment = datetime.fromisoformat(str(game["date_utc"]).replace("Z", "+00:00"))
        by_day.setdefault(eastern_day(moment), []).append(str(game["game_id"]))
    later = sorted(d for d in by_day if d >= today)
    day = later[0] if later else None
    return {"schema_version": SCHEMA_VERSION, "nba_day": today, "slate_day": day,
            "games_today": day == today, "game_ids": sorted(by_day[day]) if day else []}


def read(path: Path) -> Optional[Dict[str, Any]]:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--forecasts", default=str(FORECASTS))
    parser.add_argument("--check", action="store_true", help="exit 1 when the published NBA day is behind; write nothing")
    parser.add_argument("--now", help="ISO time, for recovery and tests; default the current time")
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else datetime.now(timezone.utc)
    out = Path(args.out)
    current = read(out)

    if args.check:
        expected = nba_day(now)
        published = (current or {}).get("nba_day")
        if published != expected:
            logger.error("published NBA day is %s, expected %s", published, expected)
            return 1
        logger.info("published NBA day %s is current", published)
        return 0

    forecasts = read(Path(args.forecasts))
    if not forecasts or not isinstance(forecasts.get("games"), list):
        logger.error("no forecast file; slate unchanged")
        return 1
    payload = slate(forecasts["games"], now)
    if current == payload:
        logger.info("slate for %s unchanged; nothing written", payload["nba_day"])
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n")
    tmp.replace(out)
    logger.info("NBA day %s: slate %s with %d game(s)%s", payload["nba_day"], payload["slate_day"],
                len(payload["game_ids"]), "" if payload["games_today"] else " (no games today; next game day)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
