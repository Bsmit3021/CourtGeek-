"""Step 8D.3D: freshness top-up on a temporary warehouse copy, then frozen inference. RESEARCH_ONLY, dry-run.

    # 1. record sources once (read-only ESPN GETs) into a fixture directory (scratch; raw ESPN is never committed)
    .venv/bin/python -m backend.scripts.research_warehouse_topup capture --base WH --fixtures DIR --game GAME_ID

    # 2. replay offline and deterministically: abstentions before, verified top-up, inference after
    .venv/bin/python -m backend.scripts.research_warehouse_topup run --base WH --fixtures DIR --work DIR

The base warehouse is only ever opened read-only and byte-copied; its SHA-256 is
checked before and after. Model artifact hashes (8D protocol) and the runtime
warehouse SHA are recorded separately; the topped-up copy is not expected to
equal the research-training warehouse.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_pregame_inference as inf  # noqa: E402
from backend.scripts import research_pregame_snapshot as collector  # noqa: E402
from backend.scripts.build_roster_index import TEAMS_URL  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.espn.client import current_season  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402
from backend.services.research import warehouse_topup as wt  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
VERIFIED_RESEARCH_WAREHOUSE = "8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa"


def validator() -> wt.Validator:
    return wt.Validator(v.open_read_only, v.run_checks, v.run_player_checks, v.load_coverage_manifest())


def _save(d: Path, name: str, payload: Any) -> None:
    p = d / name
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as f:
        json.dump({"retrieved_at": snaps.iso(datetime.now(timezone.utc)), "payload": payload}, f, sort_keys=True)


def _load(d: Path, name: str) -> Optional[wt.Fetched]:
    p = d / name
    if not p.exists():
        return None
    x = json.loads(p.read_text())
    return wt.Fetched(x["payload"], x["retrieved_at"])


def schedules_from(d: Path, teams) -> Dict[str, Optional[list]]:
    out = {}
    for t in sorted(teams):
        f = _load(d, f"schedule_{t}.json")
        out[t] = None if f is None else pi.schedule_games(f.payload)
    return out


# --------------------------------------------------------------------------- capture


def capture(base: Path, fixtures: Path, game: str) -> Dict[str, Any]:
    fixtures.mkdir(parents=True, exist_ok=True)
    store = snaps.Store(fixtures / "store")
    summary = snaps.collect(store, collector.live_sources(store.clock()), dry_run_game=game)
    snap_file = next((fixtures / "store/snapshots" / game).rglob("*.json"))
    snap = json.loads(snap_file.read_text())
    wh = inf.load_warehouse(base, json.loads(v.COVERAGE_MANIFEST.read_text()), pe.load_correction_specs())
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], wh["opponent"], wh["rows"], wh["espn_to_wh"])
    tip = snaps.parse_time(snap["game"]["scheduled_tipoff_utc"])
    teams = {snap["game"]["home_team_id"], snap["game"]["away_team_id"]}
    for p in snap["players"]:
        w = hist.wh(p["team_id"])
        if w is not None:
            teams |= {hist.espn(t) for t in pi.prior_teams(p["athlete_id"], hist, w, tip - pf.POSTGAME_LAG)} - {None}
    season = current_season()
    for t in sorted(teams):
        _save(fixtures, f"schedule_{t}.json", collector.get(f"{TEAMS_URL}/{t}/schedule", season=season))
        time.sleep(0.2)
    scheds = schedules_from(fixtures, teams)
    sides = {snap["game"]["home_team_id"], snap["game"]["away_team_id"]}
    need, _ = wt.required_games({k: s for k, s in scheds.items() if k in sides}, tip, game)
    ro = v.open_read_only(base)
    plan = wt.classify(ro.conn, need, wh["espn_to_wh"])
    ro.conn.close()
    todo = sorted(g for g, x in plan.items() if x["state"] in ("absent", "games_row_only"))
    for gid in todo:
        _save_event(fixtures, gid, need[gid]["start"])
        _save(fixtures, f"summary_{gid}.json", collector.get(SUMMARY_URL, event=gid))
        time.sleep(0.3)
    manifest = {"game": game, "snapshot": str(snap_file.relative_to(fixtures)), "teams": sorted(teams), "todo": todo,
                "plan": plan, "collect": {k: len(x) for k, x in summary.items()}}
    (fixtures / "fixture_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return manifest


def _save_event(fixtures: Path, gid: str, start: datetime) -> bool:
    """ESPN files scoreboard dates by US local day: try the UTC date, then the day before."""
    for day in (start, start - timedelta(days=1)):
        board = collector.get(collector.SCOREBOARD_URL, dates=f"{day:%Y%m%d}", limit=1000)
        ev = next((e for e in board.get("events") or [] if str(e.get("id")) == gid), None)
        if ev is not None:
            _save(fixtures, f"event_{gid}.json", ev)
            return True
    return False


# --------------------------------------------------------------------------- run


def predict(path: Path, snap, schedules, models, frozen, runtime_extra) -> Dict[str, Any]:
    wh = inf.load_warehouse(path, json.loads(v.COVERAGE_MANIFEST.read_text()), pe.load_correction_specs())
    if wh["failures"]:
        raise SystemExit(f"{path}: integrity failures {wh['failures']}")
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], wh["opponent"], wh["rows"], wh["espn_to_wh"])
    runtime = {**pi.runtime_info(inf.git_sha()), "warehouse_sha256": wh["sha256"],
               "warehouse_latest_game_utc": wh["latest_game_utc"], **runtime_extra}
    return pi.predict_game(snap, models, hist, schedules, datetime.now(timezone.utc), frozen, runtime)


def summarize(rec: Dict[str, Any]) -> Dict[str, Any]:
    reasons: Dict[str, int] = {}
    for p in rec["players"]:
        for r in p.get("abstention_reasons") or []:
            reasons[r] = reasons.get(r, 0) + 1
    full = sum(1 for p in rec["players"] if "pts_conditional" in (p.get("predictions") or {}).get("conditional_on_playing", {}))
    return {**rec["counts"], "with_all_stats": full, "freshness": {t: x["status"] for t, x in rec["freshness"].items()},
            "abstention_reasons": dict(sorted(reasons.items()))}


def run(base: Path, fixtures: Path, work: Path, expected_sha: Optional[str]) -> Dict[str, Any]:
    t0 = time.time()
    base_sha_before = wt.sha256_file(base)
    m = json.loads((fixtures / "fixture_manifest.json").read_text())
    snap = json.loads((fixtures / m["snapshot"]).read_text())
    schedules = schedules_from(fixtures, m["teams"])
    models, frozen = inf.frozen_models()
    before = predict(base, snap, schedules, models, frozen, {"topup": None})      # evaluated, not written
    t1 = time.time()
    sides = {snap["game"]["home_team_id"], snap["game"]["away_team_id"]}
    res = wt.topup(base, work, expected_base_sha=expected_sha, schedules={k: x for k, x in schedules.items() if k in sides},
                   cutoff=snaps.parse_time(snap["game"]["scheduled_tipoff_utc"]), target_game=m["game"],
                   fetch_event=lambda g: _load(fixtures, f"event_{g}.json"),
                   fetch_summary=lambda g: _load(fixtures, f"summary_{g}.json"), v=validator())
    t2 = time.time()
    rec_path = work / f"topup_record_{res.record['record_sha256'][:12]}.json"
    if not rec_path.exists():
        fd = os.open(rec_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(res.record, indent=2, sort_keys=True, default=str) + "\n")
    out = {"label": wt.LABEL, "before": summarize(before), "topup": {k: res.record[k] for k in (
        "base_warehouse_sha256", "temp_warehouse_sha256", "games_added", "player_rows_added", "quarantined",
        "unsettled_games", "base_unchanged", "record_sha256")} | {"final_validation_ok": res.record["final_validation"]["ok"]}}
    if res.temp_path is not None:
        after = predict(res.temp_path, snap, schedules, models, frozen,
                        {"topup": {"base_warehouse_sha256": res.record["base_warehouse_sha256"],
                                   "temp_warehouse_sha256": res.record["temp_warehouse_sha256"],
                                   "topup_record_sha256": res.record["record_sha256"]}})
        try:
            out["prediction_record"] = str(pi.write_record(fixtures / "store", after).relative_to(fixtures))
        except FileExistsError:
            out["prediction_record"] = "exists (one record per snapshot; not rewritten)"
        out["after"] = summarize(after)
    out["base_sha_unchanged"] = wt.sha256_file(base) == base_sha_before
    out["seconds"] = {"predict_before": round(t1 - t0, 1), "topup": round(t2 - t1, 1), "total": round(time.time() - t0, 1)}
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("capture", "run"))
    p.add_argument("--base", type=Path, required=True)
    p.add_argument("--fixtures", type=Path, required=True)
    p.add_argument("--work", type=Path)
    p.add_argument("--game")
    p.add_argument("--expected-base-sha", default=VERIFIED_RESEARCH_WAREHOUSE)
    a = p.parse_args(argv)
    for d in (a.fixtures, a.work):
        if d is not None:
            collector.check_store(d)
    if a.mode == "capture":
        print(json.dumps(capture(a.base, a.fixtures, a.game), indent=2, default=str))
    else:
        print(json.dumps(run(a.base, a.fixtures, a.work, a.expected_base_sha), indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
