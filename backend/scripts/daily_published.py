"""Has today's daily forecast already been published?

The daily forecast is scheduled twice (04:30 and 06:07 ET) because GitHub
creates scheduled runs hours late. Both runs share one concurrency group, so
they never overlap; whichever starts second checks out the first one's pushed
artifacts and asks this script whether there is anything left to do.

"Published today" means BOTH the game forecasts and the player-history
artifact were generated on today's Eastern date, at or after 04:00 ET (the
earliest a daily run may start). Either missing or older means "not
published", so a run whose player step failed is retried by the fallback.

Prints ``published=true|false`` (GITHUB_OUTPUT format). Reads only committed
files: no network, no API spending.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
EASTERN = ZoneInfo("America/New_York")
ARTIFACTS = (
    ROOT / "backend/data/predictions/game_forecasts.json",
    ROOT / "backend/data/courtgeek/player_history.json",
)
EARLIEST_HOUR = 4


def generated_today(path: Path, now: datetime) -> bool:
    try:
        stamp = json.loads(path.read_text())["generated_at"]
        made = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(EASTERN)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    today = now.astimezone(EASTERN)
    return made.date() == today.date() and made.hour >= EARLIEST_HOUR


def published(now: datetime, artifacts=ARTIFACTS) -> bool:
    return all(generated_today(path, now) for path in artifacts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--now", help="ISO time override, for tests")
    args = parser.parse_args(argv)
    now = datetime.fromisoformat(args.now) if args.now else datetime.now(timezone.utc)
    print(f"published={'true' if published(now) else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
