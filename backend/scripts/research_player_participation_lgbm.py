"""Step 8C.3: LightGBM participation classifier with calibration. RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_player_participation_lgbm --read-only PATH --out DIR \
        [--baseline-dir backend/data/research/player_baselines/step8b-8d54345b]

Reads the warehouse immutable and query-only and refuses one that fails any
integrity check. Refuses to run if the participation split differs from Step
8B (warehouse, eligible counts, frozen test digest) or if the refitted 8B
baselines do not reproduce the 8B validation metrics. Writes to DIR only:

  warehouse.json             input SHA-256, integrity result, as-of limitation
  config.json                the exact configuration and the LightGBM version
  feature_schema.json        model inputs, exclusions, banned fields
  split_manifest.json        participation split, labels, frozen test digest (not evaluated)
  tuning.json                inner-holdout grid, every trial, the choice, final params
  model.txt                  the LightGBM model (text format, raw probabilities)
  calibrator.json            the chosen method and every fitted calibrator
  calibration.json           out-of-fold folds and the training-only method selection
  population_audit.json      pregame candidate construction vs the box-score population
  feature_importance.json    gain and split importance
  metrics.json               validation metrics, bootstraps, subgroups
  predictions_validation.csv.gz
  artifact_hashes.json       SHA-256 of every file above and of REPORT.md
  REPORT.md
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
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

DEFAULT_BASELINE_DIR = ROOT / "backend/data/research/player_baselines/step8b-8d54345b"
REPRODUCE_TOLERANCE = 1e-9


def canonical(doc: Any) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n"


def write(path: Path, text: str) -> str:
    path.write_text(text)
    return pm.sha256_text(text)


def feature_schema() -> Dict[str, Any]:
    return {"label": pp.LABEL, "version": pp.VERSION, "source_schema": pb.FEATURE_SCHEMA_VERSION,
            "target": pp.TARGET, "label_rule": "1 = any stored appearance (verified zero-minute included), 0 = DNP",
            "inputs": list(pp.FEATURES), "excluded": pp.EXCLUDED_FEATURES,
            "forbidden_tokens": list(pm.FORBIDDEN_TOKENS), "banned": sorted(pf.BANNED_FEATURES),
            "postgame_lag_hours": pf.POSTGAME_LAG.total_seconds() / 3600, "windows": list(pf.WINDOWS)}


def check_baseline(baseline_dir: Optional[Path], sha: str, manifest: Dict[str, Any]) -> Dict[str, Any]:
    if baseline_dir is None:
        return {"checked": False}
    split = json.loads((baseline_dir / "split_manifest.json").read_text())
    expected = {"warehouse_sqlite_sha256": split["warehouse_sqlite_sha256"],
                "eligible": split["eligible"][pp.TARGET], "test_keys_sha256": split["test_keys_sha256"][pp.TARGET]}
    actual = {"warehouse_sqlite_sha256": sha, "eligible": manifest["eligible"],
              "test_keys_sha256": manifest["test_keys_sha256"]}
    if expected != actual:
        raise SystemExit(f"the participation split does not match Step 8B: expected {expected}, got {actual}")
    return {"checked": True, "matches": True,
            "directory": str(baseline_dir.relative_to(ROOT)) if baseline_dir.is_relative_to(ROOT) else str(baseline_dir),
            "step8b_selected_participation":
                json.loads((baseline_dir / "selection.json").read_text())["selected"][pp.TARGET]}


def check_reproduced(baseline_dir: Optional[Path], validation: Dict[str, Any]) -> Dict[str, Any]:
    """The refitted 8B baselines must give the 8B validation numbers on these rows."""
    if baseline_dir is None:
        return {"checked": False}
    recorded = json.loads((baseline_dir / "metrics.json").read_text())["validation"][pp.TARGET]
    out = {}
    for name in pp.BASELINES:
        diffs = {m: abs(recorded[name][m] - validation[name][m]) for m in ("brier", "log_loss")}
        diffs["ece"] = abs(recorded[name]["calibration"]["ece"] - validation[name]["calibration"]["ece"])
        if recorded[name]["n"] != validation[name]["n"] or max(diffs.values()) > REPRODUCE_TOLERANCE:
            raise SystemExit(f"{name} does not reproduce Step 8B validation: {diffs}")
        out[name] = {"n": recorded[name]["n"], "max_abs_difference": max(diffs.values())}
    return {"checked": True, "tolerance": REPRODUCE_TOLERANCE, "baselines": out}


def run(path: Path, out: Path, config: pp.Config, manifest: Dict[str, Any], specs,
        baseline_dir: Optional[Path] = DEFAULT_BASELINE_DIR) -> pp.Result:
    lib = pm.require_lightgbm()
    items, validation = base.load(path, manifest, specs)
    if validation["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {validation['failures']}")
    out.mkdir(parents=True, exist_ok=True)
    sha = report.file_sha256(path)
    hashes: Dict[str, str] = {}
    hashes["warehouse.json"] = write(out / "warehouse.json", canonical(
        {"label": pp.LABEL, "sqlite_sha256": sha, "integrity": validation, "as_of_limitation": base.AS_OF_LIMITATION}))
    hashes["config.json"] = write(out / "config.json", canonical(
        {"label": pp.LABEL, "version": pp.VERSION, "lightgbm": lib.__version__, **asdict(config)}))
    available = set(items[0].sample.features) if items else set(pp.FEATURES)
    if not set(pp.FEATURES) <= available:
        raise SystemExit(f"inputs not computed by player_features: {sorted(set(pp.FEATURES) - available)}")
    hashes["feature_schema.json"] = write(out / "feature_schema.json", canonical(feature_schema()))

    previous = out / "split_manifest.json"
    frozen = json.loads(previous.read_text())["test_keys_sha256"] if previous.exists() else None
    checked: Dict[str, Any] = {}

    def on_frozen(split_manifest):
        if frozen is not None and frozen != split_manifest["test_keys_sha256"]:
            raise SystemExit("the frozen test set in this directory does not match this run; use a new --out")
        checked.update(check_baseline(baseline_dir, sha, split_manifest))
        hashes["split_manifest.json"] = write(previous, canonical(
            {**split_manifest, "warehouse_sqlite_sha256": sha, "step8b": checked}))

    result = pp.run(items, config, on_frozen=on_frozen)
    reproduced = check_reproduced(baseline_dir, result.metrics["validation"])
    hashes["tuning.json"] = write(out / "tuning.json", canonical(
        {"label": pp.LABEL, **result.tuning, "final_params": result.params}))
    hashes["model.txt"] = write(out / "model.txt", result.model.to_string())
    hashes["calibrator.json"] = write(out / "calibrator.json", canonical(
        {"label": pp.LABEL, "applies_to_model_sha256": hashes["model.txt"], "chosen": result.calibration["chosen"],
         "calibrators": result.calibration["calibrators"], "output_clip": [pp.EPS, 1 - pp.EPS]}))
    hashes["calibration.json"] = write(out / "calibration.json", canonical(
        {"label": pp.LABEL, **{k: val for k, val in result.calibration.items() if k != "calibrators"}}))
    hashes["population_audit.json"] = write(out / "population_audit.json", canonical(result.population))
    hashes["feature_importance.json"] = write(out / "feature_importance.json",
                                              canonical({"label": pp.LABEL, **result.importance}))
    hashes["metrics.json"] = write(out / "metrics.json", canonical(
        {**result.metrics, "step8b_reproduced": reproduced, "warehouse_sqlite_sha256": sha,
         "as_of_limitation": base.AS_OF_LIMITATION}))
    columns = ["split", "key", "start", "y", "pregame_candidate",
               *[f"lightgbm_{m}" for m in pp.METHODS], *pp.BASELINES]
    buf = io.StringIO()
    w = csv.DictWriter(buf, columns, lineterminator="\n")
    w.writeheader()
    for p in result.predictions:
        w.writerow({k: (f"{x:.8f}" if isinstance(x, float) and k != "y" else x) for k, x in p.items()})
    base.gz_write(out / "predictions_validation.csv.gz", buf.getvalue())
    hashes["predictions_validation.csv.gz"] = report.file_sha256(out / "predictions_validation.csv.gz")
    text = markdown(result, sha, hashes, checked, reproduced, lib.__version__)
    hashes["REPORT.md"] = write(out / "REPORT.md", text)
    write(out / "artifact_hashes.json", canonical({"label": pp.LABEL, "sha256": hashes}))
    return result


def fmt_ci(b: Dict[str, Any], m: str, digits: int = 4) -> str:
    lo, hi = b[f"{m}_difference_ci95"]
    return f"{b[f'{m}_difference']:+.{digits}f} [{lo:+.{digits}f}, {hi:+.{digits}f}]"


def markdown(r: pp.Result, sha: str, hashes: Dict[str, str], checked: Dict[str, Any], reproduced: Dict[str, Any],
             version: str) -> str:
    m, t, c, pop = r.metrics, r.tuning, r.calibration, r.population
    lines = [f"# Step 8C.3 LightGBM participation classifier — {pp.LABEL}, provisional\n",
             f"- Warehouse SQLite `{sha}`", f"- Feature schema `{hashes['feature_schema.json']}`",
             f"- Model `{hashes['model.txt']}` (LightGBM {version}, {m['training']['rounds']} rounds)",
             f"- Calibrator `{hashes['calibrator.json']}` (chosen on training data: **{c['chosen']}**)",
             f"- Split matches Step 8B: {checked.get('matches', 'not checked')}; 8B baselines reproduced: "
             f"{reproduced.get('checked', False)}; test set **not evaluated**\n",
             base.AS_OF_LIMITATION + "\n",
             "## Population (conditional on the historical box score)\n",
             f"No pregame roster, injury report or inactive list is stored. Samples are box-score rows "
             f"(8B eligibility). Rebuilt pregame candidate rule: {pop['rule']}\n",
             "| Split | Samples | Pregame candidates | Coverage | Played rate (candidate / box-score only) |",
             "|---|---|---|---|---|"]
    for split in ("train", "validation"):
        s = pop[split]
        lines.append(f"| {split} | {s['samples']:,} | {s['pregame_candidates']:,} | {s['coverage']:.4f} | "
                     f"{s['pregame_candidate']['played_rate']:.4f} / "
                     f"{(s['box_score_only']['played_rate'] or float('nan')):.4f} |")
    lines.append(f"\nValidation: {pop['validation_pregame_only_candidates_absent_from_box_score']:,} pregame "
                 "candidates are absent from the target box score (traded, waived, inactive or unlisted); "
                 "they have no label and are not in the population.\n")
    lines += ["## Tuning (inner holdout from the training split)\n",
              "| Leaves | Min leaf | Rounds | Log loss | Brier |", "|---|---|---|---|---|"]
    for trial in t["trials"]:
        p, s = trial["params"], trial["inner_holdout"]
        lines.append(f"| {p['num_leaves']} | {p['min_data_in_leaf']} | {trial['best_rounds']} | "
                     f"{s['log_loss']:.5f} | {s['brier']:.5f} |")
    lines += ["\n## Calibration choice (training only: fitted on earlier out-of-fold rows, scored on the inner holdout)\n",
              "| Method | Log loss | Brier | ECE |", "|---|---|---|---|"]
    for name, s in c["selection"].items():
        lines.append(f"| {name} | {s['log_loss']:.5f} | {s['brier']:.5f} | {s['ece']:.5f} |")
    lines += ["\n## Validation (scored once; identical samples)\n",
              "| Model | n | Brier | Log loss | ECE | AUC | Mean p |", "|---|---|---|---|---|---|---|"]
    for name, s in m["validation"].items():
        lines.append(f"| {name} | {s['n']:,} | {s['brier']:.5f} | {s['log_loss']:.5f} | "
                     f"{s['calibration']['ece']:.5f} | {s['auc']:.4f} | {s['mean_predicted']:.4f} |")
    lines.append(f"\nObserved played rate {m['validation'][m['selected']]['base_rate']:.4f}.\n")
    lines += ["## Differences (game-clustered bootstrap, 95% CI; negative favours the first model)\n",
              "| Comparison | Brier | Log loss | ECE |", "|---|---|---|---|"]
    for name, b in m["validation_comparisons"].items():
        lines.append(f"| {name} | {fmt_ci(b, 'brier', 5)} | {fmt_ci(b, 'log_loss', 5)} | {fmt_ci(b, 'ece', 5)} |")
    sel = m["selected"]
    lines += [f"\n## Calibration bins (validation, {sel})\n", "| Bin | n | Mean predicted | Observed |",
              "|---|---|---|---|"]
    for b in m["validation"][sel]["calibration"]["bins"]:
        lines.append(f"| {b['bin'][0]:.1f}–{b['bin'][1]:.1f} | {b['n']:,} | {b['mean_predicted']:.4f} | "
                     f"{b['observed_rate']:.4f} |")
    lines += [f"\n## Subgroups (validation; {sel} vs {pp.REFERENCE})\n",
              "| Group | n | Played | LGBM log loss | Logistic log loss | Δ | LGBM ECE | Logistic ECE | Reliable |",
              "|---|---|---|---|---|---|---|---|---|"]
    for g, s in m["validation_subgroups"].items():
        lines.append(f"| {g} | {s['n']:,} | {s['base_rate']:.3f} | {s[sel]['log_loss']:.4f} | "
                     f"{s[pp.REFERENCE]['log_loss']:.4f} | {s['log_loss_difference']:+.4f} | {s[sel]['ece']:.4f} | "
                     f"{s[pp.REFERENCE]['ece']:.4f} | {'yes' if s['reliable'] else 'no'} |")
    lines += ["\n## Feature importance (gain)\n", "| Feature | Gain share | Splits |", "|---|---|---|"]
    for row in r.importance["importance"]:
        lines.append(f"| {row['feature']} | {row['gain_share']:.3f} | {row['splits']:,} |")
    lines += ["\n## Artifact SHA-256\n", "| File | SHA-256 |", "|---|---|"]
    for name, h in sorted(hashes.items()):
        lines.append(f"| {name} | `{h}` |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    p.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    args = p.parse_args(argv)
    result = run(args.read_only, args.out, pp.Config(), json.loads(args.manifest.read_text()),
                 pe.load_correction_specs(), args.baseline_dir)
    print(json.dumps({"selected": result.metrics["selected"],
                      "validation": {k: {m: val[m] for m in ("brier", "log_loss", "auc")}
                                     | {"ece": val["calibration"]["ece"]}
                                     for k, val in result.metrics["validation"].items()},
                      "comparisons": result.metrics["validation_comparisons"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
