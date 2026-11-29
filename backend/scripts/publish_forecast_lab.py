"""Scheduled Forecast Lab publisher: authentic pregame player-stat forecasts. RESEARCH_ONLY.

    python -m backend.scripts.publish_forecast_lab --warehouse backend/data/warehouse.sqlite

Runs `research_beta_forecast.forecast` (frozen models, research gate, quarantine) unchanged, then:

  * **Issues each game once, before tip-off.** A game is issued on the first run that finds it
    starting within `LEAD` and not yet issued. Its `timing` is the real clock reading, so it is
    `pregame` only when issued before the scheduled tip-off. A game first seen after tip-off is not
    issued at all, so nothing late is ever presented here as pregame.
  * **Keeps every issuance.** Each run's new games go into a write-once gzipped snapshot under
    `forecast_lab/snapshots/` (O_EXCL, never rewritten). The page artifact `forecast_lab.json` is
    a view rebuilt from the previous view plus the new games, and each game names its snapshot.
  * **Fails closed.** A missing warehouse, a refused gate, a model-hash mismatch, or a warehouse that
    still lists long-finished games as scheduled exits non-zero and publishes nothing.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.scripts import research_beta_forecast as rbf  # noqa: E402
from backend.services.research import beta_forecast as bf  # noqa: E402

LAB = ROOT / "backend/data/courtgeek/forecast_lab.json"
SNAPSHOTS = ROOT / "backend/data/courtgeek/forecast_lab/snapshots"
#: Issue a game when it starts within this window. Measured on this repository, GitHub delivers
#: `schedule` events 6-15 hours late, so a narrow window is never hit by a scheduled run: one that
#: covers a whole day's slate means any single run of the day issues every upcoming game, each still
#: strictly before its own tip-off. Issuing earlier never changes an estimate — features close at
#: tip-off minus the post-game lag, not at the issue time — and `timing` records the real clock.
#: Tied to the generator's own horizon: a game it cannot see cannot be issued, so the two never drift.
LEAD = rbf.HORIZON
#: Games stay on the page this long after tip-off; they remain in their snapshots forever.
RETAIN = timedelta(hours=30)
#: A scheduled game older than this means the daily results refresh has not run: refuse.
STALE_SCHEDULED = timedelta(hours=30)
#: How close to tip-off a game must be before it is issued from a warehouse that is behind on one
#: of its teams. A game is issued once, write-once, and keeps that issuance for the rest of its
#: life on the page, so issuing it from a stale warehouse degrades it permanently: on 2026-11-29
#: ORL @ DET was issued at 11:47Z with 19 of 36 PTS estimates withheld as `opponent_history_stale`,
#: and the refresh that would have settled Orlando's previous game arrived at 18:12Z, six hours
#: before tip-off and long after the issuance was sealed. While there is still this much time for a
#: later run to see a refreshed warehouse, such a game is held back rather than spent. Inside the
#: window it is issued as it stands: a pregame forecast with honest abstentions beats no forecast
#: at all, and nothing here suppresses an abstention that is genuine -- a team whose history really
#: is unavailable abstains either way, it just does so at the last run instead of the first.
DEFER_STALE_UNTIL = timedelta(hours=3)


class Refused(Exception):
    """Publishing would show stale or unverified data."""


def stale_scheduled(warehouse: Path, now: datetime) -> List[str]:
    conn = sqlite3.connect(f"file:{Path(warehouse).resolve()}?immutable=1", uri=True)
    try:
        rows = conn.execute("SELECT game_id FROM scheduled_games WHERE date_utc < ? ORDER BY date_utc",
                            ((now - STALE_SCHEDULED).isoformat(),)).fetchall()
    finally:
        conn.close()
    return [str(r[0]) for r in rows]


def behind(game: Dict[str, Any]) -> List[str]:
    """Teams in this game whose history the warehouse is behind on, worst case first."""
    return sorted(t for t, status in (game.get("freshness") or {}).items() if status != "usable")


def select_new(doc: Dict[str, Any], issued: set, now: datetime, lead: timedelta = LEAD,
               defer_until: timedelta = DEFER_STALE_UNTIL) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Games issued pregame on this run, and the ones held back for a fresher warehouse.

    Issued: before tip-off, inside the lead window, never issued before. Held back: a game the
    warehouse is behind on for either team, while tip-off is still further off than
    `defer_until`, so a later run has a real chance to issue it whole. See `DEFER_STALE_UNTIL`.
    """
    out, deferred = [], []
    for g in doc["games"]:
        tip = bf.snaps.parse_time(g["tipoff_utc"])
        if g["game_id"] in issued or not (now < tip <= now + lead):
            continue
        if g["timing"]["mode"] != bf.PREGAME or not g["timing"]["authentic_pregame"]:
            continue
        if behind(g) and tip - now > defer_until:
            deferred.append(g["game_id"])
            continue
        out.append(g)
    return out, deferred


def counts(games: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    cells = [p["stats"][s].get("value") for g in games for p in g["players"] for s in bf.STATS]
    return {"games": len(games), "players": sum(len(g["players"]) for g in games),
            "stat_estimates_generated": len(cells),
            "stat_estimates_displayed": sum(1 for c in cells if c is not None),
            "stat_estimates_withheld": sum(1 for c in cells if c is None),
            "pregame_games": sum(1 for g in games if g["timing"]["mode"] == bf.PREGAME),
            "late_issued_games": sum(1 for g in games if g["timing"]["mode"] == bf.LATE),
            **bf.interval_counts(games)}


def finalize(doc: Dict[str, Any], games: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = {k: v for k, v in doc.items() if k != "forecast_sha256"}
    out["games"] = sorted(games, key=lambda g: (g["tipoff_utc"], g["game_id"]))
    out["counts"] = counts(out["games"])
    out["forecast_sha256"] = bf.forecast_sha256(out)
    if not bf.verify(out):
        raise Refused("forecast does not verify")
    return out


def write_snapshot(doc: Dict[str, Any], directory: Path = SNAPSHOTS) -> Path:
    """Write-once: O_EXCL + 0444. An existing snapshot is never replaced."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = doc["generated_at_utc"].replace("-", "").replace(":", "")
    path = directory / f"{stamp}-{doc['forecast_sha256'][:12]}.json.gz"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "wb") as f:
        f.write(gzip.compress((json.dumps(doc, indent=1, sort_keys=True) + "\n").encode(), mtime=0))
    return path


def previous(lab: Path) -> Optional[Dict[str, Any]]:
    if not lab.exists():
        return None
    doc = json.loads(lab.read_text())
    return doc if doc.get("forecast_sha256") == bf.forecast_sha256(doc) else None


def publish(warehouse: Path, *, now: datetime, lab: Path = LAB, snapshots: Path = SNAPSHOTS,
            forecast=rbf.forecast) -> Dict[str, Any]:
    if not Path(warehouse).is_file():
        raise Refused(f"warehouse not found: {warehouse}")
    stale = stale_scheduled(warehouse, now)
    if stale:
        raise Refused(f"warehouse is stale: {len(stale)} games older than {STALE_SCHEDULED} still "
                      f"scheduled (first {stale[0]})")
    doc = forecast(warehouse, now=now)                          # gate + frozen-hash checks raise

    prev = previous(lab)
    kept = [g for g in (prev or {}).get("games", [])
            if bf.snaps.parse_time(g["tipoff_utc"]) >= now - RETAIN]
    issued = {g["game_id"] for g in kept if g["timing"]["mode"] == bf.PREGAME}
    new, deferred = select_new(doc, issued, now)
    result: Dict[str, Any] = {"status": "unchanged", "new_pregame_games": [g["game_id"] for g in new],
                              "deferred_stale_games": deferred}

    if new:
        snap = finalize(doc, new)
        path = write_snapshot(snap, snapshots)
        ref = {"file": path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path),
               "forecast_sha256": snap["forecast_sha256"], "warehouse_sha256": snap["warehouse_sha256"]}
        new = [{**g, "snapshot": ref} for g in new]
        result["snapshot"] = ref["file"]

    view_games = [g for g in kept if g["game_id"] not in {n["game_id"] for n in new}] + new
    if prev is not None and not new and len(kept) == len(prev.get("games", [])):
        return result                                            # nothing to change: no rewrite
    view = finalize(doc, view_games)
    tmp = lab.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(view, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, lab)
    result.update(status="published", **view["counts"])
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--warehouse", type=Path, required=True)
    a.add_argument("--lab", type=Path, default=LAB)
    a.add_argument("--snapshots", type=Path, default=SNAPSHOTS)
    args = a.parse_args(argv)
    try:
        out = publish(args.warehouse.expanduser(), now=datetime.now(timezone.utc),
                      lab=args.lab, snapshots=args.snapshots)
    except (Refused, bf.GateRefused) as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}), file=sys.stderr)
        return 3
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
