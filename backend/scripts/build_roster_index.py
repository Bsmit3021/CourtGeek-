"""Publish CourtGeek's current-roster search index.

    python3 -m backend.scripts.build_roster_index
    python3 -m backend.scripts.build_roster_index --dry-run

Writes `backend/data/courtgeek/roster_index.json`: one row per athlete on ESPN's
thirty current team rosters, so Today's search can find every rostered player
without any request at page view or keystroke.

**All or nothing.** A failed request, wrong team, wrong season, malformed
athlete, implausibly short roster or an athlete on two teams refuses the whole
snapshot and leaves the published file exactly as it was. One team's roster is
never mixed with another day's.

**An athlete on two rosters is refused, not resolved.** It usually means a trade
caught mid-retrieval, and nothing here can say which team is right. The next run
sees it settled.

**`retrieved_at` is when this content was first seen.** An unchanged snapshot is
not rewritten, so there are no timestamp-only commits. The cost: the stamp does
not say a quiet roster was re-checked yesterday, and readers must word it so.

Nothing here feeds a forecast.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import httpx

from backend.services.espn.client import current_season

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
logger = logging.getLogger("build_roster_index")

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "backend" / "data" / "courtgeek" / "roster_index.json"
TEAMS_URL = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/teams"
SOURCE = "espn:team-roster"
ARTIFACT_SCHEMA_VERSION = 1
FIELDS = ("athlete_id", "name", "team_espn_id", "team_abbreviation", "position")
#: ESPN team id to ESPN abbreviation. Mirrors src/lib/matchupOpponents.ts; a test
#: compares the two.
FRANCHISES: Dict[str, str] = {
    "1": "ATL", "2": "BOS", "3": "NO", "4": "CHI", "5": "CLE", "6": "DAL",
    "7": "DEN", "8": "DET", "9": "GS", "10": "HOU", "11": "IND", "12": "LAC",
    "13": "LAL", "14": "MIA", "15": "MIL", "16": "MIN", "17": "BKN", "18": "NY",
    "19": "ORL", "20": "PHI", "21": "PHX", "22": "POR", "23": "SAC", "24": "SA",
    "25": "OKC", "26": "UTAH", "27": "WSH", "28": "TOR", "29": "MEM", "30": "CHA",
}
#: Well under a real roster, and well over a truncated response.
MIN_ROSTER = 10
REQUEST_SPACING_S = 1.05
ATTEMPTS = 3


class SnapshotRefused(RuntimeError):
    """This retrieval cannot be trusted as a whole snapshot."""


def fetch_roster(team_id: str) -> Dict[str, Any]:
    last: Optional[Exception] = None
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(attempt * 2)
        try:
            response = httpx.get(f"{TEAMS_URL}/{team_id}/roster", timeout=20,
                                 headers={"Accept": "application/json", "User-Agent": "hardwood/1.0"})
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            last = exc
    raise SnapshotRefused(f"team {team_id}: retrieval failed: {last}")


def parse_roster(payload: Any, team_id: str, season: int) -> List[List[Optional[str]]]:
    """The rows for one team, or a refusal."""
    abbreviation = FRANCHISES[team_id]
    root = payload if isinstance(payload, dict) else {}
    team = root.get("team") if isinstance(root.get("team"), dict) else {}
    if str(team.get("id")) != team_id or team.get("abbreviation") != abbreviation:
        raise SnapshotRefused(f"team {team_id}: response is for {team.get('id')}/{team.get('abbreviation')}")
    year = root.get("season", {}).get("year") if isinstance(root.get("season"), dict) else None
    if year != season:
        raise SnapshotRefused(f"{abbreviation}: season {year}, expected {season}")
    athletes = root.get("athletes")
    if not isinstance(athletes, list):
        raise SnapshotRefused(f"{abbreviation}: no athlete list")
    rows: Dict[str, List[Optional[str]]] = {}
    for athlete in athletes:
        athlete = athlete if isinstance(athlete, dict) else {}
        athlete_id, name = str(athlete.get("id") or ""), athlete.get("displayName")
        if not athlete_id.isdigit() or not isinstance(name, str) or not name.strip():
            raise SnapshotRefused(f"{abbreviation}: malformed athlete {athlete_id or athlete!r:.80}")
        position = athlete.get("position") if isinstance(athlete.get("position"), dict) else {}
        code = position.get("abbreviation")
        rows[athlete_id] = [athlete_id, name.strip(), team_id, abbreviation, code if isinstance(code, str) and code else None]
    if len(rows) < MIN_ROSTER:
        raise SnapshotRefused(f"{abbreviation}: only {len(rows)} athletes")
    return list(rows.values())


def build(season: int, fetch: Callable[[str], Any] = fetch_roster, spacing: float = REQUEST_SPACING_S,
          now: Optional[datetime] = None) -> Dict[str, Any]:
    teams_of: Dict[str, str] = {}
    rows: List[List[Optional[str]]] = []
    for index, team_id in enumerate(FRANCHISES):
        if index and spacing:
            time.sleep(spacing)
        for row in parse_roster(fetch(team_id), team_id, season):
            athlete_id = str(row[0])
            if athlete_id in teams_of:
                raise SnapshotRefused(f"athlete {athlete_id} on teams {teams_of[athlete_id]} and {team_id}")
            teams_of[athlete_id] = team_id
            rows.append(row)
    rows.sort(key=lambda row: int(str(row[0])))
    return {
        "schema_version": ARTIFACT_SCHEMA_VERSION,
        "source": SOURCE,
        "season": season,
        "retrieved_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "team_count": len(FRANCHISES),
        "player_count": len(rows),
        "fields": list(FIELDS),
        "players": rows,
    }


def validate(payload: Dict[str, Any]) -> None:
    """Refuses anything the frontend must not read. Also run on the read-back."""
    players = payload.get("players")
    if payload.get("schema_version") != ARTIFACT_SCHEMA_VERSION or payload.get("fields") != list(FIELDS) or not isinstance(players, list):
        raise SnapshotRefused("contract mismatch")
    if payload.get("player_count") != len(players) or payload.get("team_count") != len(FRANCHISES):
        raise SnapshotRefused("counts do not match the rows")
    if len({row[0] for row in players}) != len(players):
        raise SnapshotRefused("duplicate athlete")
    per_team: Dict[str, int] = {}
    for row in players:
        if FRANCHISES.get(row[2]) != row[3]:
            raise SnapshotRefused(f"unmapped team on {row[0]}")
        per_team[row[2]] = per_team.get(row[2], 0) + 1
    if set(per_team) != set(FRANCHISES) or min(per_team.values()) < MIN_ROSTER:
        raise SnapshotRefused("not every franchise is whole")


def _serialize(payload: Dict[str, Any]) -> str:
    """One row per line, so a roster move is a one-line diff."""
    head = {k: v for k, v in payload.items() if k != "players"}
    rows = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in payload["players"])
    return json.dumps(head, ensure_ascii=False, separators=(",", ":"))[:-1] + ',"players":[\n' + rows + "\n]}\n"


def publish(path: Path, payload: Dict[str, Any]) -> bool:
    """True if written. An unchanged snapshot leaves the file untouched."""
    validate(payload)
    try:
        current = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        current = None
    semantic = lambda p: {k: v for k, v in p.items() if k != "retrieved_at"}
    if current is not None and semantic(current) == semantic(payload):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    try:
        tmp.write_text(_serialize(payload))
        validate(json.loads(tmp.read_text()))
        tmp.replace(path)
    finally:
        if tmp.exists():
            os.unlink(tmp)
    return True


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(OUT))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        payload = build(current_season())
        validate(payload)
        if args.dry_run:
            logger.info("dry run: %d players", payload["player_count"])
            return 0
        written = publish(Path(args.out), payload)
    except SnapshotRefused as exc:
        logger.error("roster index refused, published file unchanged: %s", exc)
        return 1
    logger.info("%s: %d players", "published" if written else "unchanged", payload["player_count"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
