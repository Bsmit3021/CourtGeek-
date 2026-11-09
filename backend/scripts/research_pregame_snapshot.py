"""Step 8D.3A: research-only pregame snapshot collector. NOT scheduled anywhere.

    # one collection pass (captures only windows that are due, T-90 / T-30)
    .venv/bin/python -m backend.scripts.research_pregame_snapshot --store DIR

    # format check now: one snapshot of the next game, labelled dry_run
    .venv/bin/python -m backend.scripts.research_pregame_snapshot --store DIR --dry-run

Sources are ESPN's public endpoints that the project already reads
(scoreboard as in services/espn/client.py, team rosters as in
build_roster_index.py, the league injury report as in track_injuries.py).
GET only. DIR must be outside backend/data/warehouse* and backend/data/courtgeek.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Sequence

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.scripts.build_roster_index import TEAMS_URL  # noqa: E402
from backend.scripts.track_injuries import INJURIES_URL  # noqa: E402
from backend.services.research import pregame_collection_ops as ops  # noqa: E402
from backend.services.research import pregame_snapshots as ps  # noqa: E402

SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
HEADERS = {"Accept": "application/json", "User-Agent": "hardwood/1.0"}
FORBIDDEN = ("backend/data/courtgeek", "backend/data/warehouse", "public")


def get(url: str, **params):
    r = httpx.get(url, params=params or None, timeout=20, headers=HEADERS, follow_redirects=True)
    r.raise_for_status()
    return r.json()


def schedule(days):
    """One request per UTC date (ESPN rejects the range form on this host), events merged by id."""
    events = {}
    for d in days:
        for ev in get(SCOREBOARD_URL, dates=d, limit=1000).get("events") or []:
            events[str(ev.get("id"))] = ev
    return {"events": [events[k] for k in sorted(events)]}


def live_sources(now: datetime) -> ps.Sources:
    days = [f"{now + timedelta(days=k):%Y%m%d}" for k in (0, 1)]
    dates = ",".join(days)
    return ps.Sources(schedule=lambda: schedule(days),
                      roster=lambda team: get(f"{TEAMS_URL}/{team}/roster"),
                      injuries=lambda: get(INJURIES_URL),
                      schedule_url=f"{SCOREBOARD_URL}?dates={{{dates}}}&limit=1000",
                      roster_url=f"{TEAMS_URL}/{{team}}/roster", injuries_url=INJURIES_URL)


def check_store(store: Path) -> None:
    r = str(store.resolve())
    if any(f in r for f in FORBIDDEN):
        raise SystemExit(f"{store}: snapshots must not live in the warehouse or public data folders")


def run_metadata() -> dict:
    """GitHub run identity, when present. Recorded on every event and snapshot, never used as a clock."""
    env = os.environ
    keys = {"github_run_id": "GITHUB_RUN_ID", "github_run_attempt": "GITHUB_RUN_ATTEMPT",
            "github_workflow": "GITHUB_WORKFLOW", "github_sha": "GITHUB_SHA", "github_event": "GITHUB_EVENT_NAME"}
    return {k: env[v] for k, v in keys.items() if env.get(v)}


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", type=Path, required=True, help="snapshot store (a worktree of the research branch in CI)")
    p.add_argument("--dry-run", action="store_true", help="snapshot the next pregame game now, labelled dry_run")
    p.add_argument("--monitor", action="store_true", help="print the coverage monitor for the store and exit")
    p.add_argument("--commit-branch", help="commit new files append-only and push to this branch (CI only)")
    p.add_argument("--no-push", action="store_true")
    a = p.parse_args(argv)
    check_store(a.store)
    run = run_metadata()
    shard = f"{run['github_run_id']}-{run.get('github_run_attempt', '1')}" if "github_run_id" in run else None
    store = ps.Store(a.store, run=run, shard=shard)
    now = store.clock()
    if a.monitor:
        print(json.dumps(ops.monitor(store, now), indent=2))
        return 0
    sources = live_sources(now)
    target = None
    if a.dry_run:
        games = [g for g in ps.parse_schedule(sources.schedule()) if g.state == "pre" and g.tipoff > now]
        if not games:
            raise SystemExit("no upcoming pregame game in the schedule window")
        target = games[0].game_id
    summary = ps.collect(store, sources, dry_run_game=target)
    print(json.dumps({"started_at": ps.iso(now), "run": run, **{k: len(v) for k, v in summary.items()}}, indent=2))
    if a.commit_branch:
        result = ops.commit_append_only(a.store, f"pregame snapshots {ps.iso(now)} run {shard or 'local'}",
                                        branch=a.commit_branch, push=not a.no_push)
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
