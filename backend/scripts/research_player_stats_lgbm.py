"""Step 8C.2: train and validate LightGBM PTS, REB and AST challengers. RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_player_stats_lgbm --read-only PATH --out DIR

Reads the warehouse immutable and query-only and refuses one that fails any
integrity check. Refuses to run unless the splits match Step 8B (same
warehouse, counts and frozen test digests per target) and the refitted
minutes model is byte-identical to the Step 8C.1 artifact. Writes to DIR:

  warehouse.json, config.json, feature_schema.json, split_manifest.json
  minutes_projection.json       LightGBM vs linear blend vs L5, OOF folds
  oof_minutes.csv.gz            training-row out-of-fold minutes projections
  <stat>/metrics.json           validation metrics, bootstraps, subgroups
  <stat>/tuning.json            every variant's grid, choice and parameters
  <stat>/feature_importance.json
  <stat>/model_<variant>.txt    LightGBM text models
  predictions_validation.csv.gz
  REPORT.md                     summary, with SHA-256 of every file above
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_player_baselines as base  # noqa: E402
from backend.scripts import research_player_minutes_lgbm as minutes_script  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_stats_lgbm as ps  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

DEFAULT_BASELINE_DIR = minutes_script.DEFAULT_BASELINE_DIR
DEFAULT_MINUTES_DIR = ROOT / "backend/data/research/player_minutes_lgbm/step8c1-8d54345b"
canonical = minutes_script.canonical


def write(path: Path, text: str, hashes: Dict[str, str], out: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    hashes[str(path.relative_to(out))] = pm.sha256_text(text)


def feature_schema() -> Dict[str, Any]:
    return {"label": ps.LABEL, "version": ps.VERSION, "source_schema": pb.FEATURE_SCHEMA_VERSION,
            "inputs": {s: {inp: list(ps.inputs(s, inp)) for inp in ps.INPUT_SETS} for s in ps.TARGETS},
            "losses": {k: {"objective": o, "tuning_metric": m} for k, (o, m) in ps.LOSSES.items()},
            "base_inputs": list(pm.FEATURES), "excluded": pm.EXCLUDED_FEATURES,
            "projections": {"pred_minutes_lgbm": "Step 8C.1 LightGBM minutes; out-of-fold on training rows",
                            "pred_minutes_blend": "OLS on minutes L3/L5/L10; out-of-fold on training rows"},
            "derived": {"<stat>_per_min_lN": "<stat>_lN_mean / minutes_lN_mean (0 when minutes are 0)",
                        "<stat>_rate_lN_x_pred_minutes": "<stat>_per_min_lN x pred_minutes_lgbm"},
            "opponent": {"features": list(of.FEATURES), "window": of.WINDOW,
                         "season_types": list(of.POSTGAME_SEASON_TYPES),
                         "rule": "opponent's last 10 finished franchise games before cutoff - postgame lag; "
                                 "missing unless the fixture's other side matches and all 10 carry totals"},
            "forbidden_tokens": list(pm.FORBIDDEN_TOKENS), "banned": sorted(pf.BANNED_FEATURES),
            "postgame_lag_hours": pf.POSTGAME_LAG.total_seconds() / 3600}


def check_upstream(baseline_dir: Optional[Path], minutes_dir: Optional[Path], sha: str,
                   manifest: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"step8b": {"checked": False}, "step8c1": {"checked": False}}
    if baseline_dir is not None:
        split = json.loads((baseline_dir / "split_manifest.json").read_text())
        expected = {"warehouse": split["warehouse_sqlite_sha256"],
                    "eligible": {t: split["eligible"][t] for t in manifest["eligible"]},
                    "test": {t: split["test_keys_sha256"][t] for t in manifest["test_keys_sha256"]}}
        actual = {"warehouse": sha, "eligible": manifest["eligible"], "test": manifest["test_keys_sha256"]}
        if expected != actual:
            raise SystemExit(f"the splits do not match Step 8B: expected {expected}, got {actual}")
        out["step8b"] = {"checked": True, "matches": True,
                         "feature_schema_sha256": pm.sha256_text((baseline_dir / "feature_schema.json").read_text())}
    if minutes_dir is not None:
        out["step8c1"] = {"checked": True, "model_sha256": pm.sha256_text((minutes_dir / "model.txt").read_text())}
    return out


def run(path: Path, out: Path, config: ps.Config, manifest: Dict[str, Any], specs,
        baseline_dir: Optional[Path] = DEFAULT_BASELINE_DIR,
        minutes_dir: Optional[Path] = DEFAULT_MINUTES_DIR) -> ps.Result:
    lib = pm.require_lightgbm()
    items, validation = base.load(path, manifest, specs)
    if validation["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {validation['failures']}")
    warehouse = v.open_read_only(path)
    try:
        opponent = of.load(warehouse.conn)
    finally:
        warehouse.conn.close()
    out.mkdir(parents=True, exist_ok=True)
    sha = report.file_sha256(path)
    hashes: Dict[str, str] = {}
    write(out / "warehouse.json", canonical({"label": ps.LABEL, "sqlite_sha256": sha, "integrity": validation,
                                             "as_of_limitation": base.AS_OF_LIMITATION}), hashes, out)
    write(out / "config.json", canonical({"label": ps.LABEL, "version": ps.VERSION, "lightgbm": lib.__version__,
                                          **asdict(config)}), hashes, out)
    write(out / "feature_schema.json", canonical(feature_schema()), hashes, out)

    previous = out / "split_manifest.json"
    frozen = json.loads(previous.read_text())["test_keys_sha256"] if previous.exists() else None
    upstream: Dict[str, Any] = {}

    def on_frozen(split_manifest):
        if frozen is not None and frozen != split_manifest["test_keys_sha256"]:
            raise SystemExit("the frozen test set in this directory does not match this run; use a new --out")
        upstream.update(check_upstream(baseline_dir, minutes_dir, sha, split_manifest))
        write(previous, canonical({**split_manifest, "warehouse_sqlite_sha256": sha, **upstream}), hashes, out)

    result = ps.run(items, opponent, config, on_frozen=on_frozen)
    minutes_sha = pm.sha256_text(result.minutes_model.to_string())
    if upstream["step8c1"]["checked"] and minutes_sha != upstream["step8c1"]["model_sha256"]:
        raise SystemExit(f"the refitted minutes model {minutes_sha} is not the Step 8C.1 model")
    write(out / "minutes_projection.json", canonical({"label": ps.LABEL, "minutes_model_sha256": minutes_sha,
                                                      **result.minutes, "oof_folds": result.folds}), hashes, out)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["key", "fold", "pred_minutes_lgbm", "pred_minutes_blend"])
    for key in sorted(result.oof):
        r = result.oof[key]
        w.writerow([key, r["fold"], f"{r['pred_minutes_lgbm']:.6f}", f"{r['pred_minutes_blend']:.6f}"])
    base.gz_write(out / "oof_minutes.csv.gz", buf.getvalue())
    for stat, rep in result.targets.items():
        variants = rep["variants"]
        write(out / stat / "tuning.json", canonical({"label": ps.LABEL, **{
            var: {k: d[k] for k in ("inputs", "tuning", "params", "rounds")} for var, d in variants.items()}}),
              hashes, out)
        write(out / stat / "feature_importance.json", canonical(
            {"label": ps.LABEL, **{var: d["importance"] for var, d in variants.items()}}), hashes, out)
        write(out / stat / "metrics.json", canonical({"label": ps.LABEL, "provisional": True, "target": stat,
                                                      "warehouse_sqlite_sha256": sha, "test": "not evaluated",
                                                      **{k: x for k, x in rep.items() if k != "variants"}}),
              hashes, out)
        for var in variants:
            write(out / stat / f"model_{var}.txt", result.models[(stat, var)].booster.model_to_string(), hashes, out)
    columns = sorted({k for p in result.predictions for k in p} - {"split", "target", "key", "start", "y"})
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["split", "target", "key", "start", "y", *columns], restval="", lineterminator="\n")
    w.writeheader()
    for p in result.predictions:
        w.writerow({k: (f"{x:.6f}" if isinstance(x, float) else x) for k, x in p.items()})
    base.gz_write(out / "predictions_validation.csv.gz", buf.getvalue())
    (out / "REPORT.md").write_text(markdown(result, sha, hashes, upstream, minutes_sha, lib.__version__))
    return result


def _row(name, m, ref=None):
    return f"| {name} | {m['mae']:.4f} | {m['rmse']:.4f} | {m['bias']:+.4f} |"


def _ci(b, metric="mae"):
    lo, hi = b[f"{metric}_difference_ci95"]
    return f"{b[f'{metric}_difference']:+.4f} [{lo:+.4f}, {hi:+.4f}]"


def markdown(r: ps.Result, sha, hashes, upstream, minutes_sha, version) -> str:
    m = r.minutes
    lines = [f"# Step 8C.2 LightGBM PTS / REB / AST — {ps.LABEL}, provisional\n",
             f"- Warehouse SQLite `{sha}`", f"- Feature schema `{hashes['feature_schema.json']}`",
             f"- Minutes model `{minutes_sha}` (Step 8C.1 match: "
             f"{minutes_sha == upstream['step8c1'].get('model_sha256')}); LightGBM {version}",
             f"- Splits match Step 8B: {upstream['step8b'].get('matches', 'not checked')}; test **not evaluated**",
             "- L1 = absolute-error loss (a median), tuned by inner-holdout MAE; L2 = squared-error loss (a mean), "
             "tuned by inner-holdout RMSE. No choice between them uses the test split.\n",
             base.AS_OF_LIMITATION + "\n", "## Minutes projections (validation)\n",
             "| Model | MAE | RMSE | Bias |", "|---|---|---|---|"]
    lines += [_row(n, s) for n, s in m["validation"].items()]
    lines.append(f"\nLightGBM − blend: MAE {_ci(m['validation_lightgbm_vs_blend'])}, "
                 f"RMSE {_ci(m['validation_lightgbm_vs_blend'], 'rmse')}.")
    if "train_out_of_fold" in m:
        oof = m["train_out_of_fold"]
        lines.append(f"Out-of-fold on training rows ({oof['lightgbm']['n']:,}): LightGBM MAE "
                     f"{oof['lightgbm']['mae']:.4f}, blend {oof['linear_blend']['mae']:.4f}, "
                     f"L5 {oof['minutes_l5']['mae']:.4f}.\n")
    for stat, rep in r.targets.items():
        v, st = rep["validation"], rep["strongest_baseline"]
        n = next(iter(v.values()))["n"]
        lines += [f"## {stat.upper()} (validation, n={n:,})\n",
                  f"Training rows with a projection: {rep['training']['with_projection']:,} of "
                  f"{rep['training']['eligible']:,}. Strongest baseline by MAE `{st['mae']}`, by RMSE "
                  f"`{st['rmse']}`; Step 8B selected `{rep['step8b_selected']}`.\n",
                  "| Model | MAE | RMSE | Bias |", "|---|---|---|---|"]
        for name, s in sorted(v.items(), key=lambda kv: kv[1]["mae"]):
            lines.append(_row(name, s))
        lines += ["", "| Comparison (Δ = first − second) | Δ MAE [95% CI] | Δ RMSE [95% CI] |", "|---|---|---|"]
        for loss, d in rep["losses"].items():
            pairs = [(f"{loss.upper()} full − strongest MAE `{st['mae']}`", d["vs_strongest_mae"]),
                     (f"{loss.upper()} full − strongest RMSE `{st['rmse']}`", d["vs_strongest_rmse"]),
                     (f"{loss.upper()} full − 8B selected", d["vs_step8b_selected"]),
                     (f"{loss.upper()} full − {loss.upper()} without minutes projection",
                      d["minutes_projection_contribution"]),
                     (f"{loss.upper()} full − {loss.upper()} without opponent", d["opponent_contribution"])]
            lines += [f"| {label} | {_ci(b)} | {_ci(b, 'rmse')} |" for label, b in pairs if b]
        if rep.get("l1_minus_l2"):
            lines.append(f"| L1 full − L2 full | {_ci(rep['l1_minus_l2'])} | {_ci(rep['l1_minus_l2'], 'rmse')} |")
        for loss in rep["losses"]:
            imp = rep["variants"][f"{loss}_full"]["importance"][:8]
            lines += ["", f"{loss.upper()} full, top features by gain: " +
                      ", ".join(f"{f['feature']} {f['gain_share']:.3f}" for f in imp)]
        for loss, d in rep["losses"].items():
            metric, ref = d["tuning_metric"], st[d["tuning_metric"]]
            lines += ["", f"{loss.upper()} full vs `{ref}` by subgroup ({metric.upper()})\n",
                      f"| Subgroup | n | {loss.upper()} | Baseline | Δ |", "|---|---|---|---|---|"]
            for g, s in d["subgroups"].items():
                a, b = s[d["model"]][metric], s[ref][metric]
                lines.append(f"| {g}{'' if s['reliable'] else ' (unreliable)'} | {s['n']:,} | {a:.4f} | {b:.4f} | "
                             f"{a - b:+.4f} |")
        lines.append("")
    lines += ["## Artifact SHA-256\n", "| File | SHA-256 |", "|---|---|"]
    lines += [f"| {k} | `{h}` |" for k, h in sorted(hashes.items())]
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    p.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    p.add_argument("--minutes-dir", type=Path, default=DEFAULT_MINUTES_DIR)
    args = p.parse_args(argv)
    result = run(args.read_only, args.out, ps.Config(), json.loads(args.manifest.read_text()),
                 pe.load_correction_specs(), args.baseline_dir, args.minutes_dir)
    print(json.dumps({s: {"strongest": r["strongest_baseline"], "l1_minus_l2": r["l1_minus_l2"]}
                      for s, r in result.targets.items()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
