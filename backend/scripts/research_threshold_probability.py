"""WP-F.2B.1: fit and score the conditional threshold-probability models.

    .venv/bin/python -m backend.scripts.research_threshold_probability \
        --warehouse backend/data/warehouse.sqlite --oof-minutes OOF.csv.gz --out DIR

RESEARCH_ONLY. Probabilities are **uncalibrated**: no calibration is fitted
here, no accuracy is claimed, and nothing written is publishable or may reach
an Action Pill. The test split is never predicted.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_stats_lgbm as ps  # noqa: E402
from backend.services.research import threshold_dataset as td  # noqa: E402
from backend.services.research import threshold_probability as tp  # noqa: E402
from backend.scripts.research_threshold_dataset import (  # noqa: E402
    load_items, provenance_of, sha256_file)

MINUTES_MODEL = ROOT / "backend/data/research/player_minutes_lgbm/step8c1-8d54345b/model.txt"
MINUTES_PROJECTION = ROOT / "backend/data/research/player_stats_lgbm/step8c2-8d54345b/minutes_projection.json"


def read_oof(path: Path) -> Dict[str, Dict[str, Any]]:
    """The Step 8C.2 out-of-fold minutes projections, keyed by player-game."""
    with gzip.open(path, "rt") as fh:
        rows = list(csv.DictReader(fh))
    return {r["key"]: {"pred_minutes_lgbm": float(r["pred_minutes_lgbm"]),
                       "pred_minutes_blend": float(r["pred_minutes_blend"]),
                       "fold": r["fold"]} for r in rows}


def validation_projections(items: Sequence[pb.Item]) -> Dict[str, Dict[str, Any]]:
    """Validation rows, projected by the frozen 8C.1 booster and the 8C.2 blend.

    Both were fitted on the training split only, so a validation row's
    projection reads no validation outcome and never its own minutes.
    """
    model = pm.MinutesModel.from_string(MINUTES_MODEL.read_text())
    record = json.loads(MINUTES_PROJECTION.read_text())
    w = record["blend_weights_full_train"]
    weights = [w["intercept"], w["l3"], w["l5"], w["l10"]]
    lgbm = model.predict(items)
    blend = ps.apply_blend(weights, items)
    return {i.key: {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b)}
            for i, a, b in zip(items, lgbm, blend)}


def audit_oof(oof: Dict[str, Dict[str, Any]], parts: Dict[str, List[pb.Item]],
              path: Path) -> Dict[str, Any]:
    """Refuse the artifact unless it is training-only and covers nothing else."""
    train = {i.key for i in parts["train"]}
    validation = {i.key for i in parts["validation"]}
    test = {i.key for i in parts["test"]}
    keys = set(oof)
    report = {
        "path": str(path), "sha256": sha256_file(path), "rows": len(oof),
        "folds": sorted({v["fold"] for v in oof.values()}),
        "in_validation": len(keys & validation), "in_test": len(keys & test),
        "outside_every_split": len(keys - train - validation - test),
    }
    for field in ("in_validation", "in_test", "outside_every_split"):
        if report[field]:
            raise pf.LeakageError(f"out-of-fold minutes artifact is unusable: {field}={report[field]}")
    return report


def run(args) -> Dict[str, Any]:
    items, info, specs = load_items(args.warehouse)
    config = tp.Config()
    parts = pb.split(list(items), config.baseline)
    data = pb.datasets(parts)
    oof = read_oof(args.oof_minutes)
    oof_audit = audit_oof(oof, parts, args.oof_minutes)

    extras: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in oof.items()}
    val_union = sorted({i.key: i for s in tp.TARGETS for i in data[s]["validation"]}.values(),
                       key=lambda i: (i.sample.start, i.key))
    extras.update(validation_projections(val_union))

    provenance = provenance_of(args.warehouse, specs, None)
    provenance.update({
        "warehouse_integrity": info,
        "oof_minutes": oof_audit,
        "minutes_model_sha256": hashlib.sha256(MINUTES_MODEL.read_bytes()).hexdigest(),
        "threshold_dataset_version": td.VERSION,
    })

    split_counts: Dict[str, Any] = {}
    digests: Dict[str, str] = {}
    report: Dict[str, Any] = {}

    for stat in tp.TARGETS:
        train_all = td.eligible_items(data[stat]["train"], stat)
        train_oof = [i for i in train_all if i.key in oof]
        validation = td.eligible_items(data[stat]["validation"], stat)
        test = td.eligible_items(data[stat]["test"], stat)
        grid = td.half_point_grid([i.y(stat) for i in train_all], td.Config())
        split_counts[stat] = {
            "train_eligible": len(train_all), "train_with_projection": len(train_oof),
            "train_without_projection": len(train_all) - len(train_oof),
            "validation_eligible": len(validation), "test_eligible": len(test),
            "thresholds": len(grid), "grid": list(grid),
            "validation_rows": len(validation) * len(grid),
        }
        digests[stat] = tp.keys_digest(test)
        tp.assert_threshold_columns(stat, "full_oof_cohort", train_oof[0], extras)
        tp.assert_threshold_columns(stat, "no_minutes_all_train", train_all[0], extras)

        val_rows_by_arm = {}
        preds: Dict[str, np.ndarray] = {}
        arms: Dict[str, Any] = {}
        for arm in config.arms:
            fit_items = train_oof if tp.arm_cohort(arm) == "oof" else train_all
            tp.forbid_test_rows(fit_items, config)
            tuning = tp.tune(stat, arm, fit_items, grid, extras, config)
            params = config.params(tuning["chosen"]["params"], tp.monotone_constraints(stat, arm))
            train_rows = tp.build_rows(fit_items, stat, arm, grid, extras)
            model, _ = tp.fit(train_rows, params, tuning["chosen"]["best_rounds"])
            vrows = tp.build_rows(validation, stat, arm, grid, extras)
            val_rows_by_arm[arm] = vrows
            p = model.predict(vrows)
            preds[arm] = p
            arms[arm] = {
                "inputs": list(model.names),
                "monotone_constraints": list(model.constraints),
                "uses_minutes_projection": tp.arm_uses_projection(arm),
                "training": {"player_games": train_rows.player_games, "rows": len(train_rows),
                             "games": train_rows.games,
                             "over_rate": float(train_rows.y.mean())},
                "rounds": tuning["chosen"]["best_rounds"],
                "tuning": tuning,
                "validation": tp.probability_metrics(vrows.y, p, config.calibration_bins),
                "validation_by_threshold": tp.by_threshold(vrows, p, config.calibration_bins),
                "monotonicity": tp.monotonicity_audit(model, validation, stat, grid, extras),
                "importance": importance(model),
            }
            if args.models:
                out = args.out / stat
                out.mkdir(parents=True, exist_ok=True)
                (out / f"model_{arm}.txt").write_text(model.to_string())

        # Leakage-safe references, on the arm-independent validation rows.
        ref_rows = val_rows_by_arm[config.arms[0]]
        base_rows = tp.build_rows(train_all, stat, "no_minutes_all_train", grid, extras)
        rates = tp.train_rate_reference(base_rows)
        normal = tp.fit_normal_reference(base_rows, tp.l10_of(base_rows, train_all, stat))
        val_l10 = tp.l10_of(ref_rows, validation, stat)
        preds["train_rate"] = tp.apply_train_rate(rates, ref_rows)
        preds["normal_l10"] = tp.apply_normal(normal, ref_rows, val_l10)

        comparisons: Dict[str, Any] = {}
        for arm in config.arms:
            for ref in tp.REFERENCES:
                comparisons[f"{arm}_vs_{ref}"] = tp.clustered_bootstrap(
                    ref_rows, preds[arm], preds[ref], config.bootstrap_reps, config.seed)
        comparisons["full_minus_no_minutes_same_cohort"] = tp.clustered_bootstrap(
            ref_rows, preds["full_oof_cohort"], preds["no_minutes_oof_cohort"],
            config.bootstrap_reps, config.seed)
        comparisons["all_train_minus_oof_cohort_no_minutes"] = tp.clustered_bootstrap(
            ref_rows, preds["no_minutes_all_train"], preds["no_minutes_oof_cohort"],
            config.bootstrap_reps, config.seed)

        report[stat] = {
            "arms": arms,
            "references": {
                "train_rate": {"method": "training OVER rate per threshold",
                               "validation": tp.probability_metrics(
                                   ref_rows.y, preds["train_rate"], config.calibration_bins)},
                "normal_l10": {**normal, "validation": tp.probability_metrics(
                    ref_rows.y, preds["normal_l10"], config.calibration_bins)},
            },
            "comparisons": comparisons,
            "grouping": {"unit": "game", "note": "a game resamples with all its players and thresholds",
                         "validation_games": ref_rows.games,
                         "validation_player_games": ref_rows.player_games,
                         "validation_rows": len(ref_rows)},
        }
        print(f"[{stat}] grid {len(grid)}  val rows {len(ref_rows)}")
        for arm in config.arms:
            m = arms[arm]["validation"]
            mono = arms[arm]["monotonicity"]
            print(f"   {arm:24s} logloss {m['log_loss']:.5f}  brier {m['brier']:.5f}"
                  f"  ece {m['ece_uncalibrated']:.4f}  mono {mono['monotone']}"
                  f" ({mono['violations']}/{mono['steps']})")
        for ref in tp.REFERENCES:
            m = report[stat]["references"][ref]["validation"]
            print(f"   {('ref:' + ref):24s} logloss {m['log_loss']:.5f}  brier {m['brier']:.5f}"
                  f"  ece {m['ece_uncalibrated']:.4f}")

    manifest = tp.manifest(split_counts, provenance, digests, config)
    manifest["targets"] = report
    return manifest


def importance(model: tp.ProbabilityModel) -> List[Dict[str, Any]]:
    gain = model.booster.feature_importance("gain")
    total = float(gain.sum()) or 1.0
    rows = [{"feature": n, "gain_share": float(g) / total} for n, g in zip(model.names, gain)]
    return sorted(rows, key=lambda r: (-r["gain_share"], r["feature"]))[:12]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--warehouse", type=Path, required=True)
    parser.add_argument("--oof-minutes", type=Path, required=True,
                        help="Step 8C.2 oof_minutes.csv.gz; audited before use")
    parser.add_argument("--out", type=Path, required=True, help="must not exist yet")
    parser.add_argument("--models", action="store_true", help="also write the boosters")
    args = parser.parse_args(argv)
    if not args.warehouse.exists():
        raise SystemExit(f"warehouse not found: {args.warehouse}")
    if not args.oof_minutes.exists():
        raise SystemExit(f"out-of-fold minutes not found: {args.oof_minutes}")
    pm.require_lightgbm()
    args.out.mkdir(parents=True, exist_ok=False)
    manifest = run(args)
    (args.out / "metrics.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
