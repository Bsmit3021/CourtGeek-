"""Step 8D.3B: storage, monitoring and schedule simulation for pregame collection. RESEARCH_ONLY.

Storage is a git worktree of a dedicated research branch. A commit may only ADD
files under snapshots/ and ledger/: a modification, deletion or rename of an
existing path is refused before anything is committed. Concurrent writers
cannot conflict, because snapshot paths are unique (game/window/capture time)
and each run appends to its own ledger shard; a rejected push is retried after
`git pull --rebase`.
"""
from __future__ import annotations

import json
import random
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.services.research import pregame_snapshots as ps

ALLOWED_TOP = ("snapshots/", "ledger/")
CANCELLED = ("POSTPONED", "CANCELED", "CANCELLED", "SUSPENDED")


class StorageFailure(Exception):
    pass


# --------------------------------------------------------------------------- git storage


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check)


def staged_changes(worktree: Path) -> List[Tuple[str, str]]:
    out = git(worktree, "diff", "--cached", "--name-status", "--no-renames").stdout
    return [tuple(line.split("\t", 1)) for line in out.splitlines() if line.strip()]  # type: ignore[misc]


def commit_append_only(worktree: Path, message: str, *, remote: str = "origin", branch: str,
                       attempts: int = 3, push: bool = True) -> Dict[str, Any]:
    """Stage new snapshot/ledger files, refuse anything but additions, commit, push with rebase retries."""
    git(worktree, "add", "--", *[p.rstrip("/") for p in ALLOWED_TOP if (worktree / p).exists()])
    changes = staged_changes(worktree)
    if not changes:
        return {"committed": False, "reason": "nothing new"}
    bad = [(s, p) for s, p in changes if s != "A" or not p.startswith(ALLOWED_TOP)]
    if bad:
        git(worktree, "reset", "-q")
        raise StorageFailure(f"refusing non-append change(s): {bad[:5]}")
    git(worktree, "commit", "-q", "-m", message)
    if not push:
        return {"committed": True, "pushed": False, "files": len(changes)}
    for attempt in range(1, attempts + 1):
        r = git(worktree, "push", remote, f"HEAD:{branch}", check=False)
        if r.returncode == 0:
            return {"committed": True, "pushed": True, "files": len(changes), "attempts": attempt}
        pull = git(worktree, "pull", "--rebase", "-q", remote, branch, check=False)
        if pull.returncode != 0:
            git(worktree, "rebase", "--abort", check=False)
            raise StorageFailure(f"rebase failed: {pull.stderr.strip()[:300]}")
    raise StorageFailure(f"push rejected {attempts} times")


# --------------------------------------------------------------------------- monitoring


def _load(path: Path) -> Optional[Dict[str, Any]]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def monitor(store: ps.Store, now: datetime) -> Dict[str, Any]:
    """Scheduled vs completed captures for every game whose tip-off has passed."""
    events = store.events()
    games = store.known_schedule()
    windows: Counter = Counter()
    postponed, integrity, duplicates = [], [], []
    conflicts = unresolved = 0
    reasons: Counter = Counter()
    lead: Dict[str, List[float]] = {w: [] for w in ps.WINDOWS}
    first_seen: Dict[str, datetime] = {}
    for e in events:
        if e["event"] == "schedule_seen":
            first_seen.setdefault(e["game"]["game_id"], ps.parse_time(e["at_utc"]))
    unavailable = []
    heartbeats = [ps.parse_time(e["at_utc"]) for e in events if e["event"] == "run_started"]
    for gid, g in sorted(games.items()):
        tip = ps.parse_time(g["scheduled_tipoff_utc"])
        if any(c in g["status_name"].upper() for c in CANCELLED):
            postponed.append(gid)
            continue
        if tip > now:
            continue
        for w in ps.WINDOWS:
            files = store.captures(gid, w)
            if len(files) > 1:
                duplicates.append(f"{gid}/{w}")
            if not files:
                seen = first_seen.get(gid)
                lo, hi = tip - ps.WINDOWS[w] - ps.TOLERANCE, tip - ps.WINDOWS[w] + ps.TOLERANCE
                alive = any(lo <= t <= hi for t in heartbeats)
                if seen is not None and seen > hi and alive:
                    unavailable.append(f"{gid}/{w}")     # window had closed before the collector knew the game
                else:
                    windows["missed"] += 1
                continue
            snap = _load(files[0])
            if snap is None or not ps.verify(snap) or ps.parse_time(snap["captured_at_utc"]) >= tip:
                integrity.append(str(files[0].relative_to(store.root)))
                windows["integrity_failure"] += 1
                continue
            windows[snap["window_status"]] += 1
            lead[w].append(snap["minutes_before_tipoff"])
            conflicts += snap["coverage"]["roster_conflicts"]
            unresolved += snap["coverage"]["injuries_unresolved"]
            reasons.update(u["reason"] for u in snap["unresolved_injury_entries"])
    expected = sum(windows.values())
    failures = Counter(e.get("source", "?") for e in events if e["event"] == "source_failure")
    return {
        "as_of_utc": ps.iso(now),
        "games_tipped_off": sum(1 for g in games.values() if ps.parse_time(g["scheduled_tipoff_utc"]) <= now
                                and g["game_id"] not in postponed),
        "windows_scheduled": expected,
        "windows_completed": expected - windows["missed"] - windows["integrity_failure"],
        "by_status": dict(sorted(windows.items())),
        "on_time_pct": round(100 * windows["on_time"] / expected, 2) if expected else None,
        "lead_minutes_median": {w: (sorted(v)[len(v) // 2] if v else None) for w, v in lead.items()},
        "unavailable_first_seen_after_window": unavailable,
        "postponed_or_cancelled": postponed,
        "missing_from_schedule": sorted({e["game"]["game_id"] for e in events if e["event"] == "game_missing_from_schedule"}),
        "schedule_changes": sum(1 for e in events if e["event"] == "schedule_change"),
        "source_failures": dict(sorted(failures.items())),
        "capture_refusals": sum(1 for e in events if e["event"] == "capture_refused"),
        "duplicate_windows": duplicates,
        "roster_conflicts": conflicts,
        "injury_identity_unresolved": unresolved,
        "injury_unresolved_by_reason": dict(sorted(reasons.items())),
        "integrity_failures": integrity,
    }


# --------------------------------------------------------------------------- simulation


@dataclass
class Cron:
    """`*/cadence` minutes during UTC hours [start, end) (end may wrap past midnight)."""
    cadence: int
    start_hour: int = 15
    end_hour: int = 5

    def active(self, t: datetime) -> bool:
        h = t.hour
        return (self.start_hour <= h or h < self.end_hour) if self.start_hour > self.end_hour \
            else self.start_hour <= h < self.end_hour

    def ticks(self, start: datetime, end: datetime) -> List[datetime]:
        t, out = start.replace(minute=0, second=0, microsecond=0), []
        while t < end:
            if t >= start and self.active(t) and t.minute % self.cadence == 0:
                out.append(t)
            t += timedelta(minutes=1)
        return out


def fake_sources(games: Sequence[Tuple[str, str, str, datetime]], clock) -> ps.Sources:
    def schedule():
        now = clock()
        return {"events": [{"id": gid, "date": ps.iso(tip),
                            "status": {"type": {"state": "pre" if now < tip else "in", "name": "STATUS_SCHEDULED"}},
                            "competitions": [{"date": ps.iso(tip), "competitors": [
                                {"homeAway": "home", "team": {"id": h}}, {"homeAway": "away", "team": {"id": a}}]}]}
                           for gid, h, a, tip in games if tip - timedelta(hours=30) <= now <= tip + timedelta(hours=4)]}
    roster = lambda t: {"team": {"id": t}, "athletes": [{"id": f"{t}{k:02d}", "displayName": f"P{t}x{k}"} for k in range(13)]}
    return ps.Sources(schedule=schedule, roster=roster, injuries=lambda: {"injuries": []})


def simulate(games: Sequence[Tuple[str, str, str, datetime]], cron: Cron, root: Path, *,
             delay: Callable[[random.Random], Optional[float]] = lambda r: 0.0, seed: int = 0,
             run_seconds: float = 20.0) -> Dict[str, Any]:
    """Drive `collect` at the cron's ticks, each delayed by delay(rng) minutes (None = run dropped)."""
    rng = random.Random(seed)
    first = min(t for *_, t in games) - timedelta(hours=4)
    last = max(t for *_, t in games) + timedelta(hours=1)
    runs = []
    for tick in cron.ticks(first, last):
        d = delay(rng)
        if d is not None:
            runs.append(tick + timedelta(minutes=d))
    clock = {"t": first}
    store = ps.Store(root, lambda: clock["t"])
    src = fake_sources(games, lambda: clock["t"])
    started = 0
    for k, t in enumerate(sorted(runs)):
        clock["t"] = t
        store.shard = f"sim-{k:05d}"
        ps.collect(store, src)
        started += 1
    clock["t"] = last
    store.shard = "sim-final"
    ps.collect(store, src)
    return {"ticks": len(cron.ticks(first, last)), "runs_started": started, "monitor": monitor(store, last)}


def season_days(start: datetime, days: int, seed: int = 0) -> List[Tuple[str, str, str, datetime]]:
    """Synthetic slates: 2-12 games a day at real-looking UTC tip-offs (incl. matinees and late West games)."""
    rng = random.Random(seed)
    slots = ["17:00", "19:30", "20:30", "23:00", "23:30", "00:00", "00:30", "01:00", "01:30", "02:00", "02:30", "03:00"]
    out, n = [], 0
    for d in range(days):
        day = start + timedelta(days=d)
        for s in sorted(rng.sample(slots, rng.randint(2, 12)), key=lambda s: (int(s[:2]) < 12, s)):
            hh, mm = map(int, s.split(":"))
            tip = day.replace(hour=hh, minute=mm) + (timedelta(days=1) if hh < 12 else timedelta())
            out.append((f"9{n:08d}", str(1 + (2 * n) % 30), str(1 + (2 * n + 1) % 30), tip))
            n += 1
    return out
