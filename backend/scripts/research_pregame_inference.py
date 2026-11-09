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
PROSPECTIVE = ROOT / "backend/data/research/prospective/protocol-1"
UNCERTAINTY = ROOT / "backend/data/research/player_uncertainty/step8d2-8d54345b"


def interval_calibration(prospective: Path = PROSPECTIVE, uncertainty: Path = UNCERTAINTY) -> Dict[str, Any]:
    """Verified frozen 8D.2 offsets (tracked files only). A missing file raises: never regenerated."""
    for f in (prospective / "protocol.json", prospective / "PROTOCOL_SHA256", uncertainty / "intervals.json",
              uncertainty / "artifact_hashes.json"):
        if not f.is_file():
            raise pi.InferenceRefused(f"interval calibration artifact missing: {f.name}")
    return pi.verify_intervals((uncertainty / "intervals.json").read_bytes(),
                               json.loads((prospective / "protocol.json").read_text()),
                               (prospective / "PROTOCOL_SHA256").read_text(),
                               json.loads((uncertainty / "artifact_hashes.json").read_text()))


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
    schemas = {k: json.loads((rs.DEFAULT_DIRS[k] / "feature_schema.json").read_text()) for k in ("8b", "8c1", "8c2", "8c3")}
    frozen = pi.verify_frozen(models, json.loads(PROTOCOL.read_text()), schemas)
    frozen["intervals"] = interval_calibration()
    return models, frozen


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
    out["baseline_8b"] = validate_8b(models, prow, rebuilt, data, config)
    out["intervals"] = validate_intervals(models, rebuilt, data, config)
    out["all_ok"] = (feat_diff == 0 and opp_diff == 0 and all(out[k]["ok"] for k in ("participation", "minutes", *ps_.TARGETS))
                     and out["baseline_8b"]["ok"] and out["intervals"]["ok"])
    return out


STEP8B_METRICS = rs.DEFAULT_DIRS["8b"] / "metrics.json"


def validate_8b(models, prow, rebuilt, data, config: pb.Config, tol: float = 1e-9) -> Dict[str, Any]:
    """Frozen 8B on the pregame path == 8B on the training path, and == Step 8B's stored validation metrics.

    The reference is metrics.json["validation"] (tracked). 8b/predictions.csv.gz holds test rows and is not read.
    """
    ref = json.loads(STEP8B_METRICS.read_text())["validation"]
    by_key = {r.key: r for r in rebuilt}
    out: Dict[str, Any] = {}
    y = np.array([i.y("participation") for i in prow])
    train_path = pr.participation_8b(models, prow, config)
    pre_path = np.array([pi.baseline_8b(models, by_key[i.key], True, False, False)["predictions"]["participation_probability"]
                         for i in prow])
    m = pb.classification_metrics(y, pre_path, config.calibration_bins)
    r = ref["participation"][pr.BASELINE_8B["participation"]]
    out["participation"] = {"n": len(prow), "max_abs_diff_vs_training_path": float(np.max(np.abs(pre_path - train_path))),
                            "log_loss": m["log_loss"], "stored_log_loss": r["log_loss"], "stored_n": r.get("n", len(prow)),
                            "brier": m["brier"], "stored_brier": r["brier"]}
    out["participation"]["ok"] = (out["participation"]["max_abs_diff_vs_training_path"] <= tol
                                  and abs(m["log_loss"] - r["log_loss"]) <= tol and abs(m["brier"] - r["brier"]) <= tol)
    for st in ("minutes", *ps_.TARGETS):
        rows = data[st]["validation"]
        yv = np.array([i.y(st) for i in rows])
        train_path = pr.conditional_8b(st, rows)
        pre_path = np.array([pi.baseline_8b(models, by_key[i.key], False, True, True)["predictions"]["conditional_on_playing"]
                             [pi.BASELINE_NAMES[st]] for i in rows])
        m = pb.regression_metrics(yv, pre_path)
        r = ref[st][pr.BASELINE_8B[st]]
        o = {"n": len(rows), "stored_n": r["n"], "max_abs_diff_vs_training_path": float(np.max(np.abs(pre_path - train_path))),
             **{k: m[k] for k in ("mae", "rmse", "bias")}, **{f"stored_{k}": r[k] for k in ("mae", "rmse", "bias")}}
        o["ok"] = (o["n"] == o["stored_n"] and o["max_abs_diff_vs_training_path"] <= tol
                   and all(abs(m[k] - r[k]) <= tol for k in ("mae", "rmse", "bias")))
        out[st] = o
    out["ok"] = all(v["ok"] for v in out.values())
    return out


def validate_intervals(models, rebuilt, data, config: pb.Config, tol: float = 1e-9) -> Dict[str, Any]:
    """Pregame interval path on 8D.2's own val_late played rows == intervals.json's stored coverage/width/score.

    Development validation only (val_late, after the val_early calibration window). No refit, no test rows.
    """
    from backend.services.research import player_uncertainty as pu
    cal = interval_calibration()
    ref = json.loads((UNCERTAINTY / "intervals.json").read_text())["stats"]
    by_key = {r.key: r for r in rebuilt}
    out: Dict[str, Any] = {}
    for st in pi.INTERVAL_STATS:
        played = [i for i in data[st]["validation"] if not i.verdict.observation.did_not_play]
        late = pu.validation_halves(played, config)["val_late"]
        rows = [by_key[i.key] for i in late]
        if st == "minutes":
            pts = models.minutes.predict(rows)
        else:
            extras = {r.key: {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b), **r.sample.features_opponent}
                      for r, a, b in zip(rows, models.minutes.predict(rows), ps_.apply_blend(models.blend_weights, rows))}
            pts = models.stats[st].predict(rows, extras)
        y = np.array([i.y(st) for i in late])
        ivs = [pi.conditional_intervals(cal, {pi.LGBM_NAMES[st]: float(p)})[st] for p in pts]
        o: Dict[str, Any] = {"n": len(late), "stored_n": ref[st]["n"]["val_late"],
                             "all_valid_nested_nonnegative": all(pi.intervals_valid(iv) for iv in ivs)}
        ok = o["n"] == o["stored_n"] and o["all_valid_nested_nonnegative"]
        for lvl in pi.INTERVAL_LEVELS:
            lo = np.array([iv["levels"][lvl]["lower"] for iv in ivs])
            hi = np.array([iv["levels"][lvl]["upper"] for iv in ivs])
            a = 1 - float(lvl)
            got = {"coverage": float(np.mean((y >= lo) & (y <= hi))), "mean_width": float(np.mean(hi - lo)),
                   "interval_score": float(np.mean((hi - lo) + 2 / a * np.clip(lo - y, 0, None)
                                                   + 2 / a * np.clip(y - hi, 0, None)))}
            r = ref[st]["methods"][pi.INTERVAL_METHOD][lvl]
            o[lvl] = {**got, **{f"stored_{k}": r[k] for k in got}}
            ok = ok and all(abs(got[k] - r[k]) <= tol for k in got)
        o["ok"] = ok
        out[st] = o
    out["ok"] = all(v["ok"] for v in out.values())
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
