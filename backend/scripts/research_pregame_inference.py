"""Step 8D.3C: frozen-model inference on pregame snapshots. RESEARCH_ONLY; nothing is published.

    # validate the pregame feature path against stored development-validation predictions
    .venv/bin/python -m backend.scripts.research_pregame_inference --warehouse PATH --validate --out DIR

    # predict every snapshot in STORE that has no record yet (before tip-off only)
    .venv/bin/python -m backend.scripts.research_pregame_inference --warehouse PATH --store STORE

The warehouse is opened immutable/read-only. The spent 8D.1 test split is dropped
right after the chronological split in --validate and never used. Team schedules
(the freshness gate's list of completed games) are fetched read-only from ESPN.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_player_pipeline_readiness as rs  # noqa: E402
from backend.scripts import research_pregame_snapshot as collector  # noqa: E402
from backend.scripts.build_roster_index import TEAMS_URL  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.espn.client import current_season  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_pipeline_readiness as pr  # noqa: E402
from backend.services.research import player_stats_lgbm as ps_  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

PROTOCOL = ROOT / "backend/data/research/player_pipeline/step8d0-8d54345b/protocol.json"


def load_warehouse(path: Path, manifest, specs) -> Dict[str, Any]:
    w = v.open_read_only(path)
    conn = w.conn
    try:
        checks = v.run_checks(w)
        player_checks, _ = v.run_player_checks(w, manifest=manifest)
        failed = [f"{c.name}: {c.detail}" for c in checks + player_checks if not c.passed]
        obs = pe.load_observations(conn)
        ctx = pe.build_context(conn, manifest, specs)
        verdicts = pe.evaluate_rows(obs, ctx)
        unknown = pe.unknown_appearances(obs, ctx)
        home = {str(r["game_id"]): int(r["home_team_id"]) for r in conn.execute("SELECT game_id, home_team_id FROM games")}
        opponent = of.load(conn)
        rows: Dict[str, set] = {}
        for gid, team in conn.execute("SELECT DISTINCT game_id, team_id FROM courtgeek_player_games WHERE provider = 'espn'"):
            rows.setdefault(str(gid), set()).add(int(team))
        espn_to_wh = {str(r[0]): int(r[1]) for r in conn.execute(
            "SELECT espn_id, team_id FROM teams WHERE conference IS NOT NULL AND espn_id IS NOT NULL")}
        latest = conn.execute("SELECT MAX(date_utc), MAX(fetched_at) FROM courtgeek_player_games WHERE provider='espn'").fetchone()
    finally:
        conn.close()
    return {"verdicts": verdicts, "unknown": unknown, "home": home, "opponent": opponent, "rows": rows, "espn_to_wh": espn_to_wh,
            "failures": failed, "sha256": report.file_sha256(path), "latest_game_utc": latest[0], "latest_fetched_at": latest[1]}


def frozen_models():
    # Generated validation exports are optional here; every model, calibrator and schema hash is still checked.
    models = pr.load_models(rs.DEFAULT_DIRS, require_generated_exports=False)
    schemas = {k: json.loads((rs.DEFAULT_DIRS[k] / "feature_schema.json").read_text()) for k in ("8c1", "8c2", "8c3")}
    return models, pi.verify_frozen(models, json.loads(PROTOCOL.read_text()), schemas)


def git_sha() -> Optional[str]:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "backend/services", "backend/scripts"],
                           cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return (r.stdout.strip() + ("+uncommitted" if dirty else "")) if r.returncode == 0 else None


# --------------------------------------------------------------------------- validation


def validate(wh: Dict[str, Any], models, config: pb.Config = pb.Config()) -> Dict[str, Any]:
    """Pregame assembler == training features, and frozen predictions == stored validation predictions."""
    samples = pf.build_features(wh["verdicts"], wh["home"], wh["unknown"])
    items = pb.build_items(wh["verdicts"], samples)
    parts = pb.split(items, config)
    dropped = len(parts.pop("test"))                    # spent 8D.1 test split: discarded unread
    data = pb.datasets(parts)
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], wh["opponent"], wh["rows"], wh["espn_to_wh"])
    _, fixtures = wh["opponent"]
    prow = data["participation"]["validation"]
    pr.assert_pre_test(prow, config)
    feat_diff = opp_diff = 0
    rebuilt = []
    for i in prow:
        o = i.verdict.observation
        fx = fixtures[o.game_id]
        r = pi.assemble(o.athlete_id, o.team_id, o.opponent_team_id, o.game_id, fx.home_team_id, fx.away_team_id,
                        i.sample.start, o.season_type, hist)
        if r.sample.features != i.sample.features or r.sample.window_reasons != i.sample.window_reasons:
            feat_diff += 1
        if r.sample.features_opponent != of.features(i.sample, o.team_id, o.opponent_team_id, *wh["opponent"]):
            opp_diff += 1
        rebuilt.append(r)
    stored = {s: rs.read_stored(rs.DEFAULT_DIRS[s] / f) for s, f in rs.STORED.items()}
    out = {"validation_rows": len(prow), "test_rows_dropped_unread": dropped,
           "feature_mismatches": feat_diff, "opponent_feature_mismatches": opp_diff}
    out["participation"] = pr.reproduce(stored["8c3"], prow, pr.participation_lgbm(models, rebuilt), "lightgbm_none")
    mkeys = {i.key for i in data["minutes"]["validation"]}
    mrows = [r for r in rebuilt if r.key in mkeys]
    out["minutes"] = pr.reproduce(stored["8c1"], mrows, models.minutes.predict(mrows), "lightgbm")
    for s in ps_.TARGETS:
        keys = {i.key for i in data[s]["validation"]}
        rows = [r for r in rebuilt if r.key in keys]
        extras = {r.key: {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b), **r.sample.features_opponent}
                  for r, a, b in zip(rows, models.minutes.predict(rows), ps_.apply_blend(models.blend_weights, rows))}
        keyed = {k.split("|", 1)[1]: x for k, x in stored["8c2"].items() if k.startswith(f"{s}|")}
        out[s] = pr.reproduce(keyed, rows, models.stats[s].predict(rows, extras), f"lightgbm_{pr.STAT_VARIANT}")
    out["all_ok"] = feat_diff == 0 and opp_diff == 0 and all(out[k]["ok"] for k in ("participation", "minutes", *ps_.TARGETS))
    return out


# --------------------------------------------------------------------------- inference


def fetch_schedule(team: str, season: int):
    try:
        return pi.schedule_games(collector.get(f"{TEAMS_URL}/{team}/schedule", season=season))
    except Exception:          # the gate turns an unavailable schedule into an abstention
        return None


def infer_store(store: Path, wh: Dict[str, Any], models, frozen, now=lambda: datetime.now(timezone.utc)) -> list:
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], wh["opponent"], wh["rows"], wh["espn_to_wh"])
    season = current_season()
    runtime = {**pi.runtime_info(git_sha()), "warehouse_sha256": wh["sha256"],
               "warehouse_latest_game_utc": wh["latest_game_utc"], "warehouse_latest_fetched_at": wh["latest_fetched_at"]}
    written = []
    for f in sorted((store / "snapshots").rglob("*.json")):
        snap = json.loads(f.read_text())
        g = snap["game"]
        teams = {g["home_team_id"], g["away_team_id"]}
        tip = snaps.parse_time(g["scheduled_tipoff_utc"])
        for p in snap["players"]:
            w = hist.wh(p["team_id"])
            if w is not None:
                teams |= {hist.espn(t) for t in pi.prior_teams(p["athlete_id"], hist, w, tip - pf.POSTGAME_LAG)} - {None}
        schedules = {}
        for t in sorted(teams):
            schedules[t] = fetch_schedule(t, season)
            time.sleep(0.2)
        try:
            rec = pi.predict_game(snap, models, hist, schedules, now(), frozen, runtime, clock=now)
            path = pi.write_record(store, rec)
        except (pi.InferenceRefused, FileExistsError) as exc:
            written.append({"snapshot": str(f.relative_to(store)), "refused": str(exc)})
            continue
        written.append({"snapshot": str(f.relative_to(store)), "record": str(path.relative_to(store)), **rec["counts"],
                        "freshness": {t: x["status"] for t, x in rec["freshness"].items()}})
    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--warehouse", type=Path, required=True)
    p.add_argument("--store", type=Path)
    p.add_argument("--validate", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    wh = load_warehouse(a.warehouse, json.loads(v.COVERAGE_MANIFEST.read_text()), pe.load_correction_specs())
    if wh["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {wh['failures']}")
    models, frozen = frozen_models()
    if a.validate:
        res = {"label": pi.LABEL, "version": pi.VERSION, "warehouse_sha256": wh["sha256"], "frozen": frozen,
               **validate(wh, models)}
        if a.out:
            a.out.mkdir(parents=True, exist_ok=False)
            (a.out / "validation.json").write_text(json.dumps(res, indent=2, sort_keys=True, default=str) + "\n")
        print(json.dumps({k: res[k] for k in res if k != "frozen"}, indent=2, default=str))
    if a.store:
        collector.check_store(a.store)
        print(json.dumps(infer_store(a.store, wh, models, frozen), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
