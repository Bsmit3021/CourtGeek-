"""Step 8D.2: predictive uncertainty and calibration research. RESEARCH_ONLY, development data only.

    .venv/bin/python -m backend.scripts.research_player_uncertainty --read-only PATH --out DIR

The frozen test split (spent by Step 8D.1) is dropped immediately after the
chronological split, before any feature, prediction or label is computed; its
keys are not even digested. Frozen 8B/8C models are loaded read-only and their
file hashes are checked before and after the run. Every fitted object is a new
research candidate; nothing is written outside DIR, which must not exist yet.

Outputs: config.json, intervals.json, calibration.json, minutes_median.json,
integrity.json, REPORT.md, artifact_hashes.json.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_player_baselines as base  # noqa: E402
from backend.scripts import research_player_pipeline_readiness as rs  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.services.research import player_pipeline_readiness as pr  # noqa: E402
from backend.services.research import player_uncertainty as pu  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

EXPECTED_WAREHOUSE = "8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa"
STEP8D1 = ROOT / "backend/data/research/player_pipeline/step8d1-8d54345b"
CI_REPS, CI_SEED = 1000, 8032


def frozen_hashes(dirs: Dict[str, Path]) -> Dict[str, str]:
    out = {}
    for step, d in dirs.items():
        for p in sorted(d.rglob("*")):
            if p.is_file():
                out[f"{step}/{p.relative_to(d)}"] = pr.sha256_file(p)
    for p in sorted(STEP8D1.iterdir()):
        out[f"8d1/{p.name}"] = pr.sha256_file(p)
    return out


def oof_extras(path: Path, rows: Sequence[pb.Item], opponent, config: pb.Config) -> Dict[str, Dict[str, Any]]:
    """8C.2's chronological out-of-fold minutes projections for training rows, plus opponent context."""
    train_end, _ = config.boundaries
    keys = {i.key for i in rows}
    out: Dict[str, Dict[str, Any]] = {}
    with gzip.open(path, "rt") as f:
        for r in csv.DictReader(f):
            if r["key"] in keys:
                out[r["key"]] = {"pred_minutes_lgbm": float(r["pred_minutes_lgbm"]),
                                 "pred_minutes_blend": float(r["pred_minutes_blend"])}
    if any(i.sample.start >= train_end for i in rows):
        raise pu.LeakageError("OOF extras are for training rows only")
    for k, x in of.context([i for i in rows if i.key in out], *opponent).items():
        out[k].update(x)
    return out


def frozen_params(dirs) -> Dict[str, Dict[str, Any]]:
    t = json.loads((dirs["8c1"] / "tuning.json").read_text())
    out = {"minutes": {"params": t["final_params"], "rounds": t["chosen"]["best_rounds"]}}
    for s in ("pts", "reb", "ast"):
        x = json.loads((dirs["8c2"] / s / "tuning.json").read_text())
        out[s] = {"params": x[pr.STAT_VARIANT]["params"], "rounds": x[pr.STAT_VARIANT]["rounds"],
                  "l1_params": x["l1_full"]["params"], "l1_rounds": x["l1_full"]["rounds"]}
    return out


# --------------------------------------------------------------------------- intervals


def evaluate(rows, y, lo, hi, level, groups) -> Dict[str, Any]:
    lo, hi = np.clip(lo, 0, None), np.maximum(np.clip(hi, 0, None), np.clip(lo, 0, None))
    c = pu.coverage(y, lo, hi)
    a = 1 - level
    c["interval_score"] = float(np.mean((hi - lo) + 2 / a * np.clip(lo - y, 0, None) + 2 / a * np.clip(y - hi, 0, None)))
    c["coverage_ci95"] = pu.coverage_ci(rows, y, lo, hi, CI_REPS, CI_SEED)
    sub = {}
    for g, ix in sorted(groups.items()):
        x = pu.coverage(y[ix], lo[ix], hi[ix])
        sub[g] = {"n": x["n"], "reliable": x["n"] >= pu.RELIABLE_MIN_N, "coverage": x["coverage"],
                  "mean_width": x["mean_width"]}
    c["subgroups"] = sub
    return c


def intervals(stat, models, fp, joint, extras_val, train_rows, extras_train, config, candidate, starts):
    played = [i for i in joint[stat] if not i.verdict.observation.did_not_play]
    halves = pu.validation_halves(played, config)
    early, late = halves["val_early"], halves["val_late"]
    inner = pm.inner_split(train_rows, pm.Config())
    itrain, ihold = inner["inner_train"], inner["inner_holdout"]
    pu.assert_before(itrain, ihold, "inner fold")
    pu.assert_before(ihold, late, "train-fold calibration")
    pu.assert_before(early, late, "val_early calibration")
    y = lambda rows: np.array([i.y(stat) for i in rows])
    y_late, y_early, y_hold = y(late), y(early), y(ihold)
    groups: Dict[str, List[int]] = {}
    for k, i in enumerate(late):
        for g in pr.groups(i, candidate, config, starts):
            groups.setdefault(g, []).append(k)

    frozen = lambda rows, ex: pr.conditional_lgbm(models, stat, rows, ex)
    f_late, f_early, f_hold = frozen(late, extras_val), frozen(early, extras_val), frozen(ihold, extras_train)

    p = fp[stat]
    point_obj = {"objective": "regression_l1"} if stat == "minutes" else {"objective": "regression"}
    refit = pu.fit_candidate(stat, itrain, extras_train, p["params"], p["rounds"], point_obj, config)
    r_hold, r_late = pu.predict(refit, stat, ihold, extras_train), pu.predict(refit, stat, late, extras_val)
    q_params = p["params"] if stat == "minutes" else p["l1_params"]
    q_rounds = p["rounds"] if stat == "minutes" else p["l1_rounds"]
    qmodels = {q: pu.fit_candidate(stat, itrain, extras_train, q_params, q_rounds,
                                   {"objective": "quantile", "alpha": q}, config) for q in pu.QUANTILES}
    qpred = lambda rows, ex: pu.sort_quantiles(np.column_stack([pu.predict(qmodels[q], stat, rows, ex)
                                                                for q in pu.QUANTILES]))
    Q_late, Q_early, Q_hold = qpred(late, extras_val), qpred(early, extras_val), qpred(ihold, extras_train)
    col = {q: k for k, q in enumerate(pu.QUANTILES)}

    out: Dict[str, Any] = {"n": {"inner_train": len(itrain), "inner_holdout": len(ihold), "val_early": len(early),
                                 "val_late": len(late)},
                           "windows": {n: [min(i.sample.start for i in r).isoformat(), max(i.sample.start for i in r).isoformat()]
                                       for n, r in (("inner_train", itrain), ("inner_holdout", ihold),
                                                    ("val_early", early), ("val_late", late))},
                           "methods": {}}
    M = out["methods"]
    for level in pu.LEVELS:
        L = str(level)
        a, b = pu.residual_offsets(y_hold - f_hold, level)
        M.setdefault("frozen_train_residuals_in_sample", {})[L] = evaluate(late, y_late, f_late + a, f_late + b, level, groups) | {"offsets": [a, b]}
        a, b = pu.residual_offsets(y_early - f_early, level)
        M.setdefault("frozen_val_early_residual_asymmetric", {})[L] = evaluate(late, y_late, f_late + a, f_late + b, level, groups) | {"offsets": [a, b]}
        q = pu.absolute_offset(y_early - f_early, level)
        M.setdefault("frozen_val_early_abs_conformal", {})[L] = evaluate(late, y_late, f_late - q, f_late + q, level, groups) | {"offsets": [-q, q]}
        a, b = pu.residual_offsets(y_hold - r_hold, level)
        M.setdefault("refit_point_trainfold_residual", {})[L] = evaluate(late, y_late, r_late + a, r_late + b, level, groups) | {"offsets": [a, b]}
        lo_q, hi_q = pu.quantile_columns(level)
        lo, hi = Q_late[:, col[lo_q]], Q_late[:, col[hi_q]]
        M.setdefault("lgbm_quantile_raw", {})[L] = evaluate(late, y_late, lo, hi, level, groups)
        e = pu.cqr_offset(y_hold, Q_hold[:, col[lo_q]], Q_hold[:, col[hi_q]], level)
        M.setdefault("lgbm_quantile_cqr_trainfold", {})[L] = evaluate(late, y_late, lo - e, hi + e, level, groups) | {"cqr_offset": e}
        e = pu.cqr_offset(y_early, Q_early[:, col[lo_q]], Q_early[:, col[hi_q]], level)
        M.setdefault("lgbm_quantile_cqr_val_early", {})[L] = evaluate(late, y_late, lo - e, hi + e, level, groups) | {"cqr_offset": e}
    out["quantile_crossing_rate_before_sort_val_late"] = float(np.mean(np.any(np.diff(np.column_stack(
        [pu.predict(qmodels[q], stat, late, extras_val) for q in pu.QUANTILES]), axis=1) < 0, axis=1)))
    out["pinball_loss_val_late"] = {str(q): float(np.mean(np.maximum(q * (y_late - Q_late[:, col[q]]),
                                                                       (q - 1) * (y_late - Q_late[:, col[q]]))))
                                    for q in pu.QUANTILES}
    return out, {"refit": refit, "q50_late": Q_late[:, col[0.5]], "late": late, "f_late": f_late}


# --------------------------------------------------------------------------- calibration


def ev_calibration(stat, models, joint, extras_val, config) -> Dict[str, Any]:
    rows = joint[stat]
    h = pu.validation_halves(rows, config)
    pu.assert_before(h["val_early"], h["val_late"], "EV recalibration")
    out: Dict[str, Any] = {}
    parts = {}
    for name, r in h.items():
        p = pr.participation_lgbm(models, r)
        c = pr.conditional_lgbm(models, stat, r, extras_val)
        yu = np.array([pr.outcome(i, stat) for i in r])
        played = np.array([not i.verdict.observation.did_not_play for i in r])
        parts[name] = (p, c, yu, played)
    pe_, ce, ye, ple = parts["val_early"]
    pl, cl, yl, _ = parts["val_late"]
    ue, ul = pe_ * ce, pl * cl
    lin = pu.fit_linear(ue, ye)
    iso = pu.pav(ue, ye)
    shift = float(np.mean(ye[ple] - ce[ple]))
    cands = {"frozen_pipeline_raw": ul, "linear_val_early": lin[0] + lin[1] * ul,
             "isotonic_val_early": pu.apply_isotonic(iso, ul), "conditional_mean_shift_val_early": pl * np.clip(cl + shift, 0, None)}
    out["val_early_raw_reference"] = {k: v for k, v in pu.decile_gap(ye, ue).items() if k != "deciles"}
    out["fitted"] = {"linear_intercept_slope": list(lin), "isotonic_knots": len(iso[0]), "conditional_shift": shift}
    out["n"] = {"val_early": len(ye), "val_late": len(yl)}
    out["val_late"] = {k: {**pu.decile_gap(yl, p), **pb.regression_metrics(yl, p)} for k, p in cands.items()}
    return out


def participation_calibration(models, ready, config) -> Dict[str, Any]:
    h = pu.validation_halves(ready, config)
    pu.assert_before(h["val_early"], h["val_late"], "P(play) recalibration")
    bins = config.calibration_bins
    pe_, pl = pr.participation_lgbm(models, h["val_early"]), pr.participation_lgbm(models, h["val_late"])
    ye, yl = pp.labels(h["val_early"]), pp.labels(h["val_late"])
    ab = pu.fit_platt(pe_, ye)
    iso = pu.pav(pe_, ye)
    m = lambda p: (lambda x: {"log_loss": x["log_loss"], "brier": x["brier"], "ece": x["calibration"]["ece"],
                              "auc": x["auc"], "mean_predicted": x["mean_predicted"]})(pp.metrics(yl, p, bins))
    return {"n": {"val_early": len(ye), "val_late": len(yl)}, "observed_rate_val_late": float(yl.mean()),
            "val_early_raw_ece": pp.metrics(ye, pe_, bins)["calibration"]["ece"], "platt_ab": list(ab),
            "val_late": {"frozen_8c3_calibrated": m(pl), "platt_on_top_val_early": m(pu.apply_platt(ab, pl)),
                         "isotonic_on_top_val_early": m(np.clip(pu.apply_isotonic(iso, pl), 1e-6, 1 - 1e-6))}}


def minutes_median(models, joint, extras_val, train_rows, extras_train, fp, config) -> Dict[str, Any]:
    """How far the L1 (median) minutes model sits from a conditional mean, on validation."""
    played = [i for i in joint["minutes"] if not i.verdict.observation.did_not_play]
    y = np.array([i.y("minutes") for i in played])
    f = pr.conditional_lgbm(models, "minutes", played, extras_val)
    r = y - f
    inner = pm.inner_split(train_rows, pm.Config())["inner_train"]
    p = fp["minutes"]
    l1 = pu.fit_candidate("minutes", inner, {}, p["params"], p["rounds"], {"objective": "regression_l1"}, config)
    l2 = pu.fit_candidate("minutes", inner, {}, p["params"], p["rounds"], {"objective": "regression"}, config)
    a, b = pu.predict(l1, "minutes", played, {}), pu.predict(l2, "minutes", played, {})
    order = np.argsort(f, kind="stable")
    dec = [{"n": int(len(c)), "mean_pred": float(f[c].mean()), "mean_obs": float(y[c].mean()),
            "mean_resid": float(r[c].mean()), "median_resid": float(np.median(r[c]))} for c in np.array_split(order, 10)]
    skew = float(np.mean((r - r.mean()) ** 3) / (r.std() ** 3))
    return {"n_played_validation": len(y), "frozen_8c1_l1": {"mean_observed": float(y.mean()), "mean_predicted": float(f.mean()),
                                                           "mean_residual": float(r.mean()), "median_residual": float(np.median(r)),
                                                           "residual_skewness": skew, "share_below_prediction": float(np.mean(y < f))},
            "deciles": dec,
            "inner_train_refits_same_shape": {"l1_median": pb.regression_metrics(y, a), "l2_mean": pb.regression_metrics(y, b)}}


# --------------------------------------------------------------------------- run


def canonical(doc: Any) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n"


def run(path: Path, out: Path, manifest, specs, dirs=rs.DEFAULT_DIRS, config: pb.Config = pb.Config()) -> Dict[str, Any]:
    if out.exists():
        raise SystemExit(f"{out} exists; Step 8D.2 outputs are written once")
    lib = pm.require_lightgbm()
    sha = report.file_sha256(path)
    if sha != EXPECTED_WAREHOUSE:
        raise SystemExit(f"warehouse {sha} is not the evaluated snapshot")
    before = frozen_hashes(dirs)
    items, integrity = base.load(path, manifest, specs)
    if integrity["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {integrity['failures']}")
    parts = pb.split(items, config)
    dropped = len(parts.pop("test"))              # spent frozen test: discarded before any use
    every = pr.pre_test(items, config)
    del items
    data = pb.datasets(parts)
    for t in data.values():
        for rows in t.values():
            pu.assert_development(rows, config)
    opponent, _, _ = rs.load_extra(path, config)
    models = pr.load_models(dirs)
    candidate, _ = pp.population_audit(every)
    starts = pb.season_starts(every)
    fp = frozen_params(dirs)

    prow = data["participation"]["validation"]
    joint = pr.joint_population(prow)
    extras_val = pr.extras_for(models, joint["ready"], opponent)
    docs: Dict[str, Any] = {"intervals.json": {"label": pu.LABEL, "stats": {}},
                            "calibration.json": {"label": pu.LABEL, "expected_value": {}}}
    for s in pr.STATS:
        train_rows = data[s]["train"]
        extras_train = {} if s == "minutes" else oof_extras(dirs["8c2"] / "oof_minutes.csv.gz", train_rows, opponent, config)
        if s != "minutes":
            train_rows = [i for i in train_rows if i.key in extras_train]
        res, _ = intervals(s, models, fp, joint, extras_val, train_rows, extras_train, config, candidate, starts)
        docs["intervals.json"]["stats"][s] = res
        docs["calibration.json"]["expected_value"][s] = ev_calibration(s, models, joint, extras_val, config)
    docs["calibration.json"]["participation"] = participation_calibration(models, joint["ready"], config)
    docs["minutes_median.json"] = {"label": pu.LABEL, **minutes_median(models, joint, extras_val, data["minutes"]["train"],
                                                                        {}, fp, config)}
    after = frozen_hashes(dirs)
    docs["integrity.json"] = {"label": pu.LABEL, "warehouse_sha256": sha, "integrity_failures": integrity["failures"],
                              "test_rows_dropped_unread": dropped, "frozen_files_checked": len(before),
                              "frozen_files_unchanged": before == after, "frozen_hashes": before}
    docs["config.json"] = {"label": pu.LABEL, "version": pu.VERSION, "lightgbm": lib.__version__,
                           "levels": pu.LEVELS, "quantiles": pu.QUANTILES, "validation_cut": pu.VALIDATION_CUT,
                           "embargo_days": pu.EMBARGO.days, "coverage_ci": {"reps": CI_REPS, "seed": CI_SEED, "unit": "game"},
                           "baseline_config": config.__dict__, "frozen_hyperparameters_reused": fp,
                           "scope": "development data only (train < 2026-01-01, validation < 2026-04-13); test split spent and unread"}
    if before != after:
        raise SystemExit("a frozen artifact changed during the run")
    out.mkdir(parents=True)
    hashes = {}
    for name, doc in docs.items():
        text = canonical(doc)
        (out / name).write_text(text)
        hashes[name] = pm.sha256_text(text)
    text = markdown(docs)
    (out / "REPORT.md").write_text(text)
    hashes["REPORT.md"] = pm.sha256_text(text)
    (out / "artifact_hashes.json").write_text(canonical({"label": pu.LABEL, "sha256": hashes}))
    return docs


def markdown(docs) -> str:
    iv, cal, mm = docs["intervals.json"]["stats"], docs["calibration.json"], docs["minutes_median.json"]
    L = [f"# Step 8D.2 uncertainty and calibration research — {pu.LABEL}\n",
         "Development data only. Test split spent (Step 8D.1) and dropped unread. Frozen models unchanged; "
         "every method below is a new research candidate. Evaluation set: val_late "
         f"(validation rows from {pu.VALIDATION_CUT}).\n", "## Conditional-on-playing intervals (val_late)\n"]
    for s, x in iv.items():
        L += [f"### {s} (n val_late {x['n']['val_late']:,})\n", "| Method | " + " | ".join(
            f"{int(float(l)*100)}% cov [95% CI] / width" for l in map(str, pu.LEVELS)) + " |", "|---" * 4 + "|"]
        for m, byl in x["methods"].items():
            L.append(f"| {m} | " + " | ".join(
                f"{byl[str(l)]['coverage']:.3f} [{byl[str(l)]['coverage_ci95'][0]:.3f}, {byl[str(l)]['coverage_ci95'][1]:.3f}] / "
                f"{byl[str(l)]['mean_width']:.2f}" for l in pu.LEVELS) + " |")
        L.append("")
    L += ["## Expected-value decile calibration (val_late, fitted on val_early)\n",
          "| Stat | Method | Gap ratio | RMSE | Bias |", "|---|---|---|---|---|"]
    for s, x in cal["expected_value"].items():
        for m, y in x["val_late"].items():
            L.append(f"| {s} | {m} | {y['ratio']:.4f} | {y['rmse']:.4f} | {y['bias']:+.3f} |")
    p = cal["participation"]["val_late"]
    L += ["\n## P(play) (val_late)\n", "| Method | Log loss | ECE |", "|---|---|---|"]
    L += [f"| {k} | {v['log_loss']:.5f} | {v['ece']:.4f} |" for k, v in p.items()]
    f = mm["frozen_8c1_l1"]
    L += ["\n## L1 median minutes vs expected minutes (validation played rows)\n",
          f"Mean observed {f['mean_observed']:.3f}, mean predicted {f['mean_predicted']:.3f}, mean residual "
          f"{f['mean_residual']:+.3f}, median residual {f['median_residual']:+.3f}, skewness {f['residual_skewness']:.3f}.\n"]
    return "\n".join(L) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    a = p.parse_args(argv)
    run(a.read_only, a.out, json.loads(a.manifest.read_text()), pe.load_correction_specs())
    print((a.out / "REPORT.md").read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
