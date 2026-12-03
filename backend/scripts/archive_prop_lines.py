"""Preserve the first nonempty pregame line capture per game, without prices or API calls."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MARKETS = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast"}


def stamp(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result if result.tzinfo else None
    except ValueError:
        return None


def archive_lines(payload, directory: Path, captured: datetime):
    day = payload.get("slate_date")
    if not isinstance(day, str) or day != captured.astimezone(ZoneInfo("America/New_York")).date().isoformat():
        return
    path = directory / (day + ".json")
    archive = json.loads(path.read_text()) if path.exists() else {"day": day, "games": []}
    if archive.get("day") != day:
        raise ValueError("prop archive date mismatch")
    seen = {g["game_id"] for g in archive["games"]}
    grouped = {}
    for athlete, rows in payload["players"].items():
        for row in rows:
            update, line = stamp(row.get("last_update")), row.get("line")
            book, stat = row.get("bookmaker_key"), MARKETS.get(row.get("market"))
            if not update or update > captured or not book or not stat or not isinstance(line, (int, float)) or not math.isfinite(line):
                continue
            grouped.setdefault(row["game_id"], []).append({"athlete_id": athlete, "stat": stat, "book": book, "line": line})
    changed = False
    for game in payload["games"]:
        gid, tip = game["game_id"], stamp(game["commence_time"])
        if gid in seen or not tip or not captured < tip or not grouped.get(gid):
            continue
        archive["games"].append({"game_id": gid, "captured_at": captured.astimezone(timezone.utc).isoformat(), "lines": grouped[gid]})
        seen.add(gid)
        changed = True
    if changed:
        directory.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(archive, separators=(",", ":")) + "\n")
        tmp.replace(path)
