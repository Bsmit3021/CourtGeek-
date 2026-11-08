"""Step 8C.1: train and validate the LightGBM minutes challenger. RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_player_minutes_lgbm --read-only PATH --out DIR \
        [--baseline-dir backend/data/research/player_baselines/step8b-8d54345b]

Reads the warehouse immutable and query-only and refuses one that fails any
integrity check (shared with Step 8B). Refuses to run if the minutes split it
builds differs from the Step 8B artifacts: same warehouse, same eligible
counts, same frozen test-key digest. Writes to DIR, never to a production
forecast location:

  warehouse.json             input SHA-256, integrity result, as-of limitation
  config.json                the exact configuration and the LightGBM version
  feature_schema.json        model inputs, exclusions, banned fields; its SHA-256 is in REPORT.md
  split_manifest.json        minutes split counts and ranges, frozen test digest (not evaluated)
  tuning.json                the inner-holdout grid, every trial and the choice
  model.txt                  the LightGBM model (text format)
  feature_importance.json    gain and split importance
  metrics.json               validation: LightGBM vs L3/L5/L10, bootstrap, subgroups
  predictions_validation.csv.gz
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
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

DEFAULT_BASELINE_DIR = ROOT / "backend/data/research/player_baselines/step8b-8d54345b"


def canonical(doc: Any) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n"


def write(path: Path, text: str) -> str:
    path.write_text(text)
    return pm.sha256_text(text)


def feature_schema() -> Dict[str, Any]:
    return {"label": pm.LABEL, "version": pm.VERSION, "source_schema": pb.FEATURE_SCHEMA_VERSION,
            "inputs": list(pm.FEATURES), "excluded": pm.EXCLUDED_FEATURES,
            "forbidden_tokens": list(pm.FORBIDDEN_TOKENS), "banned": sorted(pf.BANNED_FEATURES),
            "postgame_lag_hours": pf.POSTGAME_LAG.total_seconds() / 3600, "windows": list(pf.WINDOWS)}


def check_baseline(baseline_dir: Optional[Path], sha: str, manifest: Dict[str, Any]) -> Dict[str, Any]:
    if baseline_dir is None:
        return {"checked": False}
    split = json.loads((baseline_dir / "split_manifest.json").read_text())
    expected = {"warehouse_sqlite_sha256": split["warehouse_sqlite_sha256"],
                "eligible": split["eligible"][pm.TARGET], "test_keys_sha256": split["test_keys_sha256"][pm.TARGET]}
    actual = {"warehouse_sqlite_sha256": sha, "eligible": manifest["eligible"],
              "test_keys_sha256": manifest["test_keys_sha256"]}
    if expected != actual:
        raise SystemExit(f"the minutes split does not match Step 8B: expected {expected}, got {actual}")
    schema = (baseline_dir / "feature_schema.json").read_text()
    return {"checked": True, "directory": str(baseline_dir.relative_to(ROOT)) if baseline_dir.is_relative_to(ROOT)
            else str(baseline_dir), "matches": True, "step8b_feature_schema_sha256": pm.sha256_text(schema),
            "step8b_selected_minutes": json.loads((baseline_dir / "selection.json").read_text())["selected"]["minutes"]}


def run(path: Path, out: Path, config: pm.Config, manifest: Dict[str, Any], specs,
        baseline_dir: Optional[Path] = DEFAULT_BASELINE_DIR) -> pm.Result:
    lib = pm.require_lightgbm()
    items, validation = base.load(path, manifest, specs)
    if validation["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {validation['failures']}")
    out.mkdir(parents=True, exist_ok=True)
    sha = report.file_sha256(path)
    hashes: Dict[str, str] = {}
    hashes["warehouse.json"] = write(out / "warehouse.json", canonical(
        {"label": pm.LABEL, "sqlite_sha256": sha, "integrity": validation, "as_of_limitation": base.AS_OF_LIMITATION}))
    hashes["config.json"] = write(out / "config.json", canonical(
        {"label": pm.LABEL, "version": pm.VERSION, "lightgbm": lib.__version__, **asdict(config)}))
    available = set(items[0].sample.features) if items else set(pm.FEATURES)
    if not set(pm.FEATURES) <= available:
        raise SystemExit(f"inputs not computed by player_features: {sorted(set(pm.FEATURES) - available)}")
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

    result = pm.run(items, config, on_frozen=on_frozen)
    hashes["tuning.json"] = write(out / "tuning.json", canonical({"label": pm.LABEL, **result.tuning,
                                                                  "final_params": result.params}))
    hashes["model.txt"] = write(out / "model.txt", result.model.to_string())
    hashes["feature_importance.json"] = write(out / "feature_importance.json",
                                              canonical({"label": pm.LABEL, **result.importance}))
    hashes["metrics.json"] = write(out / "metrics.json", canonical(
        {**result.metrics, "warehouse_sqlite_sha256": sha, "as_of_limitation": base.AS_OF_LIMITATION}))
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["split", "key", "start", "y", "lightgbm", pm.BASELINE], lineterminator="\n")
    w.writeheader()
    for p in result.predictions:
        w.writerow({k: (f"{x:.6f}" if isinstance(x, float) else x) for k, x in p.items()})
    base.gz_write(out / "predictions_validation.csv.gz", buf.getvalue())
    (out / "REPORT.md").write_text(markdown(result, sha, hashes, checked, lib.__version__))
    return result


def markdown(r: pm.Result, sha: str, hashes: Dict[str, str], checked: Dict[str, Any], version: str) -> str:
    m, t = r.metrics, r.tuning
    boot = m["validation_vs_baseline"]
    lines = [f"# Step 8C.1 LightGBM minutes challenger — {pm.LABEL}, provisional\n",
             f"- Warehouse SQLite `{sha}`", f"- Feature schema `{hashes['feature_schema.json']}`",
             f"- Model `{hashes['model.txt']}` (LightGBM {version}, {m['training']['rounds']} rounds)",
             f"- Split matches Step 8B: {checked.get('matches', 'not checked')}; test set **not evaluated**\n",
             base.AS_OF_LIMITATION + "\n", "## Tuning (inner holdout from the training split)\n",
             "| Objective | Leaves | Min leaf | Rounds | MAE | RMSE |", "|---|---|---|---|---|---|"]
    for trial in t["trials"]:
        p, s = trial["params"], trial["inner_holdout"]
        lines.append(f"| {p['objective']} | {p['num_leaves']} | {p['min_data_in_leaf']} | {trial['best_rounds']} | "
                     f"{s['mae']:.4f} | {s['rmse']:.4f} |")
    lines.append(f"\nInner-holdout L5 baseline: MAE {t['inner_holdout_minutes_l5']['mae']:.4f}.\n")
    lines += ["## Validation (scored once)\n", "| Model | n | MAE | RMSE | Bias |", "|---|---|---|---|---|"]
    for name, s in m["validation"].items():
        lines.append(f"| {name} | {s['n']:,} | {s['mae']:.4f} | {s['rmse']:.4f} | {s['bias']:+.4f} |")
    lines += [f"\nLightGBM − L5, game-clustered bootstrap ({boot['reps']} reps, {boot['games']} games): "
              f"MAE {boot['mae_difference']:+.4f} [{boot['mae_difference_ci95'][0]:+.4f}, "
              f"{boot['mae_difference_ci95'][1]:+.4f}], RMSE {boot['rmse_difference']:+.4f} "
              f"[{boot['rmse_difference_ci95'][0]:+.4f}, {boot['rmse_difference_ci95'][1]:+.4f}].\n",
              "## Subgroups (validation)\n", "| Group | n | LightGBM MAE | L5 MAE | Δ | Reliable |",
              "|---|---|---|---|---|---|"]
    for g, s in m["validation_subgroups"].items():
        lines.append(f"| {g} | {s['n']:,} | {s['lightgbm']['mae']:.4f} | {s[pm.BASELINE]['mae']:.4f} | "
                     f"{s['mae_difference']:+.4f} | {'yes' if s['reliable'] else 'no'} |")
    lines += ["\n## Feature importance (gain)\n", "| Feature | Gain share | Splits |", "|---|---|---|"]
    for row in r.importance["importance"]:
        lines.append(f"| {row['feature']} | {row['gain_share']:.3f} | {row['splits']:,} |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    p.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    args = p.parse_args(argv)
    result = run(args.read_only, args.out, pm.Config(), json.loads(args.manifest.read_text()),
                 pe.load_correction_specs(), args.baseline_dir)
    print(json.dumps({"validation": result.metrics["validation"],
                      "vs_baseline": result.metrics["validation_vs_baseline"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
