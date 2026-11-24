"""Step 8D.3B task 5B: one fail-closed prospective collection cycle. RESEARCH_ONLY. INACTIVE.

    .venv/bin/python -m backend.scripts.research_prospective_cycle run --store STORE --tmp DIR \
        --repo OWNER/NAME --freeze-utc ISO [--commit-branch BRANCH [--no-push]]

One idempotent pass, in this order, each stage only calling the existing Task 1-5A code:

  1. ledger    scan the ESPN scoreboard (Eastern dates today-3 .. today+1) into the eligible-games
               ledger (task 5A): new games, schedule changes and post-game finals; outages recorded.
               Then catch up: up to 7 older dates (freeze .. now, from the calendar) that still lack
               a settled read, oldest first; a failed date stays outstanding and is retried next run.
               Recovery only adds schedule evidence: it never creates snapshots or predictions.
  2. snapshot  `pregame_snapshots.collect`: capture due T-90/T-30 windows; a window whose tip-off
               has passed is logged `window_missed` (never back-filled)
  3. infer     for each T-90/T-30 snapshot with no prediction record, while still pregame: resolve
               the dated immutable release (T-30 pinned to T-90), record the sources (`capture`) on
               that release's verified file, then `run_pipeline_release` pinned to the SAME tag.
               A snapshot whose tip-off passed without a record is logged `prediction_missed`.
  4. outcomes  `research_prospective_outcomes.collect` for predicted games the ledger shows final,
               no earlier than tip-off + 24 h (the collector re-checks game end + 24 h itself)
  5. status    `research_prospective_score status --ledger`: counts, capture, alerts. No accuracy.

Every stage outcome is appended to this run's own ledger shard (ledger/<run>.jsonl). Nothing is
deleted or rewritten; a stage failure never stops the stages after it and is never reported as a
capture. The run's JSON summary goes to ops/cycle-<stamp>-<run>.json and status to status/.

`--commit-branch` commits ONLY additions under the research directories, plus pure appends to
eligible/ledger.jsonl (checked byte-for-byte against HEAD); anything else aborts the commit.

Exit codes: 0 healthy, 3 degraded (a source failed or something was refused; evidence logged),
5 HALT (integrity, hash, timing or tampering: stop and review).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_eligible_games as eg  # noqa: E402
from backend.scripts import research_pregame_pipeline as e2e  # noqa: E402
from backend.scripts import research_pregame_snapshot as collector  # noqa: E402
from backend.scripts import research_prospective_outcomes as po  # noqa: E402
from backend.scripts import research_prospective_score as sc  # noqa: E402
from backend.services.research import pregame_collection_ops as ops  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402
from backend.services.research import prospective_protocol as pp  # noqa: E402
from backend.services.research import warehouse_release as wr  # noqa: E402
from backend.services.research import warehouse_topup as wt  # noqa: E402

VERSION = "prospective-cycle-8d3b.1"
EXIT_OK, EXIT_DEGRADED, EXIT_HALT = 0, 3, 5
WINDOWS = ("T-90", "T-30")
#: Directories this workflow may add files to in the research store (the branch is private).
COMMIT_TOPS = ("snapshots/", "ledger/", "predictions/", "outcomes/", "ops/", "status/", "eligible/")
APPEND_ONLY_FILES = ("eligible/ledger.jsonl",)


@dataclass
class Deps:
    """Everything external. Production: live ESPN reads + GitHubTransport; tests: synthetic fakes."""
    clock: Callable[[], datetime]
    scoreboard: Callable[[str], Dict[str, Any]]
    snapshot_sources: snaps.Sources
    capture: Callable[[Path, Path, Path], Dict[str, Any]]
    transport: wr.Transport
    outcome_fetch: Callable[[str], wt.Fetched]
    pipeline_kw: Dict[str, Any] = field(default_factory=dict)


class PinnedResolver:
    """The release chosen for `capture` is the release inference uses: never a newer one in between."""

    def __init__(self, inner: wr.Resolver, tag: str):
        self.inner, self.tag = inner, tag

    def resolve_prospective(self, tipoff: datetime, *, pinned_tag: Optional[str] = None) -> wr.Resolved:
        if pinned_tag is not None and pinned_tag != self.tag:
            raise wr.ReleaseRefused("window_pin_mismatch", f"{pinned_tag} != {self.tag}", halt=True)
        return self.inner.resolve_prospective(tipoff, pinned_tag=self.tag)


def _et_dates(now: datetime) -> List[str]:
    return [(now.astimezone(eg.EASTERN) + timedelta(days=k)).strftime("%Y%m%d") for k in range(-3, 2)]


def _snapshots(store: Path) -> List[Dict[str, Any]]:
    out = []
    for f in sorted((store / "snapshots").rglob("*.json")):
        try:
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            out.append({"path": f, "invalid": True})
            continue
        out.append({"path": f, "snap": s, "invalid": not snaps.verify(s)})
    return out


def _has_record(store: Path, gid: str, window: str) -> bool:
    return any((store / "predictions" / gid / window).glob("*.json"))


def _logged(events: Sequence[Dict[str, Any]], event: str, **match: Any) -> bool:
    return any(e.get("event") == event and all(e.get(k) == v for k, v in match.items()) for e in events)


def cycle(store: Path, tmp: Path, freeze: datetime, deps: Deps, run_id: str) -> Dict[str, Any]:
    store, tmp = Path(store), Path(tmp)
    collector.check_store(store)
    clock = deps.clock
    started = clock()
    log = snaps.Store(store, clock=clock, run={"cycle": VERSION, "run_id": run_id}, shard=f"cycle-{run_id}")
    log.log("cycle_started", version=VERSION)
    s: Dict[str, Any] = {"version": VERSION, "label": "RESEARCH_ONLY", "run_id": run_id,
                         "started_at_utc": snaps.iso(started), "halt": [], "degraded": []}

    # 1. eligible-games ledger (independent denominator): the rolling window, then the oldest backlog
    try:
        ledger = eg.Ledger(store / "eligible", clock=clock)
        recent = _et_dates(started)
        r = eg.scan(ledger, recent, deps.scoreboard)
        s["ledger"] = {k: len(v) for k, v in r.items()}
        if r["failed"]:
            s["degraded"].append(f"schedule_scan_failed:{','.join(r['failed'])}")
        todo = eg.backlog(ledger.lines(), freeze, clock(), skip=recent)
        b = eg.scan(ledger, todo["dates"], deps.scoreboard) if todo["dates"] else {"ok": [], "failed": []}
        left = eg.backlog(ledger.lines(), freeze, clock(), skip=recent)["outstanding"]
        s["backlog"] = {"scanned": b["ok"], "failed": b["failed"], "outstanding_after": left,
                        "observed": len(b.get("observed", [])), "changed": len(b.get("changed", []))}
        if b["failed"]:
            s["degraded"].append(f"backlog_scan_failed:{','.join(b['failed'])}")
        if left:
            s["degraded"].append(f"backlog_outstanding:{left}")
    except eg.LedgerCorrupt as exc:
        s["halt"].append(f"eligible_ledger_corrupt:{exc}")
    log.log("stage_ledger", result=s.get("ledger"), backlog=s.get("backlog"))

    # 2. pregame snapshots (window_missed logged by the collector itself)
    snap_store = snaps.Store(store, clock=clock, run={"cycle": VERSION, "run_id": run_id}, shard=f"snap-{run_id}")
    r = snaps.collect(snap_store, deps.snapshot_sources)
    s["snapshots"] = {k: len(v) for k, v in r.items()}
    if r["failures"] or r["refused"]:
        s["degraded"].append("snapshot_sources_failed_or_refused")

    # 3. inference on the dated immutable release
    events = log.events()
    s["inference"] = []
    for item in _snapshots(store):
        if item["invalid"]:
            s["halt"].append(f"snapshot_invalid:{item['path'].name}")
            continue
        snap = item["snap"]
        gid, window, sha = str(snap["game"]["game_id"]), snap.get("window"), snap["snapshot_sha256"]
        if window not in WINDOWS or _has_record(store, gid, window):
            continue
        tip = snaps.parse_time(snap["game"]["scheduled_tipoff_utc"])
        now = clock()
        if now >= tip:                                   # too late: counted, never back-filled
            if not _logged(events, "prediction_missed", game_id=gid, window=window):
                log.log("prediction_missed", game_id=gid, window=window, snapshot_sha256=sha, tipoff=snaps.iso(tip),
                        noticed_at=snaps.iso(now))
            s["inference"].append({"game_id": gid, "window": window, "status": "prediction_missed"})
            continue
        res = _infer(store, tmp, deps, snap, item["path"], tip, run_id)
        log.log("inference_attempt", game_id=gid, window=window, snapshot_sha256=sha, **res)
        s["inference"].append({"game_id": gid, "window": window, **res})
        if res.get("halt") or res["exit_code"] == e2e.EXIT_HALT:
            s["halt"].append(f"inference_halt:{gid}/{window}:{res['status']}")
        elif res["exit_code"] not in (e2e.EXIT_OK, e2e.EXIT_DUPLICATE):
            s["degraded"].append(f"inference_{res['status']}:{gid}/{window}")

    # 4. outcomes (final per the ledger, and at least 24 h after tip-off)
    s["outcomes"] = []
    try:
        known = eg.state(eg.Ledger(store / "eligible").lines())["games"]
    except eg.LedgerCorrupt:
        known = {}
    for gdir in sorted((store / "predictions").glob("*")) if (store / "predictions").exists() else []:
        gid = gdir.name
        if any((store / "outcomes" / gid).glob("*.json")):
            continue
        cur = (known.get(gid) or {}).get("latest")
        if not eg.is_final(cur):
            continue
        if clock() < snaps.parse_time(cur["scheduled_tipoff_utc"]) + pp.SETTLE_DELAY:
            continue
        r = po.collect(store, gid, deps.outcome_fetch, clock)
        log.log("outcome_attempt", game_id=gid, status=r["status"], reason=r.get("reason"),
                outcome_record=r.get("outcome_record"))
        s["outcomes"].append({"game_id": gid, "status": r["status"], "reason": r.get("reason")})
        code = po.exit_code(r)
        if code == po.EXIT_INTEGRITY:
            s["halt"].append(f"outcome_integrity:{gid}:{r.get('reason')}")
        elif code == po.EXIT_REFUSED and r["status"] not in ("premature",):
            s["degraded"].append(f"outcome_{r['status']}:{gid}")

    # 5. operational status only (no prediction is compared with an outcome)
    try:
        st = sc.status(store, None, freeze, clock(), ledger=store / "eligible")
        s["status"] = {k: st.get(k) for k in ("status", "eligible_games", "captured_primary_windows", "capture_rate",
                                             "days_observed", "scored_primary_rows", "analysis_due", "alerts",
                                             "missed_primary_windows")}
        if st["status"] == "halt":
            s["halt"].append("status_halt")
    except sc.Refused as exc:
        s["status"] = {"status": exc.status, "reason": exc.reason}
        (s["halt"] if exc.code == sc.EXIT_INTEGRITY else s["degraded"]).append(f"status_{exc.status}")
    s["snapshot_monitor"] = ops.monitor(snap_store, clock())
    stamp = f"{clock():%Y%m%dT%H%M%SZ}-{run_id}"
    _write_once(store / "status" / f"{stamp}.json", s.get("status") or {})
    s["finished_at_utc"] = snaps.iso(clock())
    s["exit_code"] = EXIT_HALT if s["halt"] else EXIT_DEGRADED if s["degraded"] else EXIT_OK
    _write_once(store / "ops" / f"cycle-{stamp}.json", s)
    log.log("cycle_finished", exit_code=s["exit_code"], halt=s["halt"], degraded=s["degraded"])
    return s


def _infer(store, tmp, deps, snap, path, tip, run_id) -> Dict[str, Any]:
    gid, window, sha = str(snap["game"]["game_id"]), snap["window"], snap["snapshot_sha256"]
    resolver = wr.Resolver(deps.transport, tmp / "cache", clock=deps.clock)
    try:
        pin = e2e.t90_pin(store, snap)
        release = resolver.resolve_prospective(tip, pinned_tag=pin["pinned_release_tag"])
    except wr.ReleaseRefused as exc:
        return {"status": "warehouse_release_refused", "reason": exc.reason, "halt": exc.halt,
                "exit_code": e2e.EXIT_HALT if exc.halt else e2e.EXIT_REFUSED}
    fixtures = tmp / "fixtures" / gid / window / f"{sha[:12]}-{run_id}"
    try:
        deps.capture(path, release.path, fixtures)
    except Exception as exc:                            # a failed source read writes no record
        return {"status": "source_capture_failed", "reason": f"{type(exc).__name__}: {exc}",
                "exit_code": e2e.EXIT_REFUSED, "warehouse_release_tag": release.tag}
    r = e2e.run_pipeline_release(path, store, PinnedResolver(resolver, release.tag), tmp / "work" / f"{gid}-{window}-{run_id}",
                                 e2e.fixture_sources(fixtures), clock=deps.clock, **deps.pipeline_kw)
    out = {k: r.get(k) for k in ("status", "reason", "halt", "prediction_record", "prediction_record_sha256",
                                 "warehouse_release_tag") if r.get(k) is not None}
    out["exit_code"] = e2e.exit_code(r)
    return out


def _write_once(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n")


# --------------------------------------------------------------------------- append-only commit


def commit_research(worktree: Path, message: str, *, branch: str, push: bool = True, attempts: int = 3) -> Dict[str, Any]:
    """Stage the research directories; refuse anything but additions and pure appends; push with retries."""
    worktree = Path(worktree)
    tops = [t.rstrip("/") for t in COMMIT_TOPS if (worktree / t).exists()]
    if not tops:
        return {"committed": False, "reason": "nothing new"}
    ops.git(worktree, "add", "--", *tops)
    changes = ops.staged_changes(worktree)
    if not changes:
        return {"committed": False, "reason": "nothing new"}
    bad = []
    for status, p in changes:
        if not p.startswith(COMMIT_TOPS):
            bad.append((status, p))
        elif status == "M" and p in APPEND_ONLY_FILES:
            old = ops.git(worktree, "show", f"HEAD:{p}").stdout
            if not (worktree / p).read_text().startswith(old):
                bad.append(("rewrite", p))
        elif status != "A":
            bad.append((status, p))
    if bad:
        ops.git(worktree, "reset", "-q")
        raise ops.StorageFailure(f"refusing non-append change(s): {bad[:5]}")
    ops.git(worktree, "commit", "-q", "-m", message)
    if not push:
        return {"committed": True, "pushed": False, "files": len(changes)}
    for attempt in range(1, attempts + 1):
        if ops.git(worktree, "push", "origin", f"HEAD:{branch}", check=False).returncode == 0:
            return {"committed": True, "pushed": True, "files": len(changes), "attempts": attempt}
        pull = ops.git(worktree, "pull", "--rebase", "-q", "origin", branch, check=False)
        if pull.returncode != 0:
            ops.git(worktree, "rebase", "--abort", check=False)
            raise ops.StorageFailure(f"rebase failed: {pull.stderr.strip()[:300]}")
    raise ops.StorageFailure(f"push rejected {attempts} times")


# --------------------------------------------------------------------------- CLI (live deps)


def live_deps(repo: str, now: datetime) -> Deps:  # pragma: no cover - network; tests inject synthetic Deps
    clock = lambda: datetime.now(timezone.utc)
    return Deps(clock=clock, scoreboard=eg.live_fetch, snapshot_sources=collector.live_sources(now),
                capture=lambda snap, base, fx: e2e.capture(snap, base, fx),
                transport=wr.GitHubTransport(repo), outcome_fetch=po.live_fetch)


def main(argv: Optional[Sequence[str]] = None, *, deps: Optional[Deps] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("run",))
    p.add_argument("--store", type=Path, required=True, help="research store (a worktree of the research branch)")
    p.add_argument("--tmp", type=Path, required=True, help="runner scratch: release cache, fixtures, top-up work")
    p.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    p.add_argument("--freeze-utc", required=True, help="protocol-1 freeze time (its commit time)")
    p.add_argument("--run-id", default=f"{os.environ.get('GITHUB_RUN_ID', 'local')}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}")
    p.add_argument("--threshold-protocol-dir", type=Path,
                   help="WP-F.3B: issue threshold probabilities from this frozen protocol directory. "
                        "Omitted (the default), the cycle behaves exactly as before and writes v5 records.")
    p.add_argument("--commit-branch", help="commit additions/appends to this research branch (CI only)")
    p.add_argument("--no-push", action="store_true")
    a = p.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.run_id):
        p.error("bad --run-id")
    try:
        freeze = snaps.parse_time(a.freeze_utc)
    except ValueError as exc:
        p.error(str(exc))
    if deps is None:
        if not a.repo:
            p.error("--repo is required (or set GITHUB_REPOSITORY)")
        deps = live_deps(a.repo, datetime.now(timezone.utc))
    if a.threshold_protocol_dir:
        from backend.scripts import research_threshold_prospective as tpx
        try:
            deps.pipeline_kw["thresholds"] = tpx.load_issuer(a.threshold_protocol_dir).block_for
        except Exception as exc:                 # a bad freeze stops the run before any inference
            print(json.dumps({"version": VERSION, "halt": [f"threshold_protocol: {exc}"],
                              "exit_code": EXIT_HALT}, indent=2))
            return EXIT_HALT
    s = cycle(a.store, a.tmp, freeze, deps, a.run_id)
    if a.commit_branch:
        try:
            s["commit"] = commit_research(a.store, f"research: prospective cycle {a.run_id}", branch=a.commit_branch,
                                          push=not a.no_push)
        except ops.StorageFailure as exc:
            s["commit"] = {"committed": False, "error": str(exc)}
            s["exit_code"] = EXIT_HALT
    print(json.dumps(s, indent=2, sort_keys=True, default=str))
    return s["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
