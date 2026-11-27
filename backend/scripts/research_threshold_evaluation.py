"""WP-F.3: freeze the evaluation contract, then read the reserved test split once.

Two phases, deliberately two commands, because the whole value of the freeze
is that it happened before the test outcomes were read:

    # 1. no test outcome is read here
    python -m backend.scripts.research_threshold_evaluation freeze \
        --warehouse W.sqlite --oof-minutes OOF.csv.gz \
        --models-from F2B2_DIR --out FREEZE_DIR

    # 2. refuses unless the freeze still verifies
    python -m backend.scripts.research_threshold_evaluation evaluate \
        --warehouse W.sqlite --oof-minutes OOF.csv.gz \
        --freeze FREEZE_DIR --out EVAL_DIR

RESEARCH_ONLY. The results are an independent chronological holdout, not
prospective forecasts: nothing was issued before a game. No probability is
published, no Action Pill is enabled, and a PASS authorises entry into
prospective validation only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import threshold_calibration as tc  # noqa: E402
from backend.services.research import threshold_dataset as td  # noqa: E402
from backend.services.research import threshold_evaluation as te  # noqa: E402
from backend.services.research import threshold_probability as tp  # noqa: E402
from backend.scripts.research_threshold_dataset import (  # noqa: E402
    load_items, provenance_of, sha256_file)
from backend.scripts.research_threshold_probability import (  # noqa: E402
    MINUTES_MODEL, audit_oof, read_oof, validation_projections)

FREEZE_FILE = "freeze.json"
DIGEST_FILE = "freeze.sha256"


def booster_parameters(text: str) -> Dict[str, Any]:
    """The hyperparameters recorded inside the frozen booster itself.

    Read from the artifact rather than re-derived, because the artifact is
    what will be evaluated: a re-derivation could differ from it and nobody
    would know which one produced the numbers.
    """
    block = text.split("parameters:", 1)
    if len(block) < 2:
        raise ValueError("booster text carries no parameter block")
    found: Dict[str, Any] = {}
    for key, value in re.findall(r"^\[(\w+): ?(.*)\]$", block[1], flags=re.M):
        if key in ("num_iterations", "num_leaves", "min_data_in_leaf", "max_bin", "seed",
                   "learning_rate", "feature_fraction", "lambda_l2", "objective", "metric",
                   "deterministic", "force_row_wise", "monotone_constraints_method"):
            found[key] = value
    return found


def setup(args):
    """Everything both phases share. Reads no test outcome."""
    items, info, specs = load_items(args.warehouse)
    pconfig = tp.Config()
    parts = pb.split(list(items), pconfig.baseline)
    data = pb.datasets(parts)
    oof_minutes = read_oof(args.oof_minutes)
    oof_audit = audit_oof(oof_minutes, parts, args.oof_minutes)
    extras: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in oof_minutes.items()}
    val_union = sorted({i.key: i for s in tp.TARGETS for i in data[s]["validation"]}.values(),
                       key=lambda i: (i.sample.start, i.key))
    extras.update(validation_projections(val_union))
    provenance = provenance_of(args.warehouse, specs, None)
    provenance.update({
        "warehouse_integrity": info,
        "oof_minutes": oof_audit,
        "minutes_model_sha256": hashlib.sha256(MINUTES_MODEL.read_bytes()).hexdigest(),
        "threshold_dataset_version": td.VERSION,
        "probability_model_version": tp.VERSION,
        "calibration_version": tc.VERSION,
    })
    return data, extras, provenance, pconfig


def per_stat(data, stat: str):
    train_all = td.eligible_items(data[stat]["train"], stat)
    validation = td.eligible_items(data[stat]["validation"], stat)
    test = td.eligible_items(data[stat]["test"], stat)
    grid = td.half_point_grid([i.y(stat) for i in train_all], td.Config())
    return train_all, validation, test, grid


def span(items) -> Dict[str, Any]:
    return {"player_games": len(items),
            "first": min((i.sample.start for i in items), default=None).isoformat() if items else None,
            "last": max((i.sample.start for i in items), default=None).isoformat() if items else None}


# ------------------------------------------------------------------- phase 1: freeze


def do_freeze(args) -> int:
    data, extras, provenance, pconfig = setup(args)
    model_paths: Dict[str, Path] = {}
    grids: Dict[str, Sequence[float]] = {}
    hyperparameters: Dict[str, Any] = {}
    rounds: Dict[str, int] = {}
    digests: Dict[str, str] = {}
    counts: Dict[str, int] = {}
    validation_reference: Dict[str, Any] = {}
    spans: Dict[str, Any] = {}

    for stat in tp.TARGETS:
        train_all, validation, test, grid = per_stat(data, stat)
        source = args.models_from / stat / f"model_{te.PRIMARY_ARM}.txt"
        if not source.exists():
            raise SystemExit(f"frozen model not found: {source}")
        text = source.read_text()
        model = tp.ProbabilityModel.from_string(stat, te.PRIMARY_ARM, text)
        params = booster_parameters(text)

        model_paths[stat] = source
        grids[stat] = grid
        hyperparameters[stat] = params
        rounds[stat] = int(params["num_iterations"])
        # Keys only. No test outcome is read in this phase.
        digests[stat] = tp.keys_digest(test)
        counts[stat] = len(test)
        spans[stat] = {"train": span(train_all), "validation": span(validation),
                       "test": span(test)}

        # The validation number the drift gate will be measured against. It
        # comes from the validation split, which this evaluation is allowed to
        # read; it is recorded now so it cannot be chosen later.
        vrows = tp.build_rows(validation, stat, te.PRIMARY_ARM, grid, extras)
        validation_reference[stat] = {
            "log_loss": tp.log_loss(vrows.y, model.predict(vrows)),
            "rows": len(vrows), "player_games": vrows.player_games, "games": vrows.games,
        }
        print(f"[{stat}] grid {len(grid)}  test {len(test)} pg  digest {digests[stat][:12]}  "
              f"rounds {rounds[stat]}  leaves {params['num_leaves']}  "
              f"val ll {validation_reference[stat]['log_loss']:.5f}")

    calibration = {
        "version": tc.VERSION,
        "method": te.CALIBRATION_METHOD,
        "protocol_sha256": tc.protocol_sha256(tc.build_protocol()),
        "map_shape": "identity; one non-decreasing map per statistic was selected and it is the identity",
        "selected_on": "out-of-fold training rows only",
        "independently_evaluated_before_now": False,
    }
    document = te.freeze(
        model_paths=model_paths, grids=grids, hyperparameters=hyperparameters, rounds=rounds,
        calibration=calibration, test_key_digests=digests, test_counts=counts,
        provenance=provenance)
    document["validation_reference"] = validation_reference
    document["split_spans"] = spans
    document["slice_definitions"] = te.slice_definitions()
    digest = te.freeze_sha256(document)

    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / FREEZE_FILE).write_text(json.dumps(document, indent=1, sort_keys=True) + "\n")
    (args.out / DIGEST_FILE).write_text(digest + "\n")
    for stat, path in model_paths.items():
        target = args.out / stat
        target.mkdir(parents=True, exist_ok=True)
        (target / f"model_{te.PRIMARY_ARM}.txt").write_text(path.read_text())
    print(f"\nfroze {len(model_paths)} models; freeze_sha256 {digest}")
    print(f"wrote {args.out}")
    print("no test-split outcome was read in this phase")
    return 0


# ----------------------------------------------------------------- phase 2: evaluate


def do_evaluate(args) -> int:
    document = json.loads((args.freeze / FREEZE_FILE).read_text())
    recorded = (args.freeze / DIGEST_FILE).read_text().strip()
    model_paths = {s: args.freeze / s / f"model_{te.PRIMARY_ARM}.txt" for s in tp.TARGETS}
    verification = te.verify_freeze(document, recorded, model_paths)
    print(f"freeze verified: {verification}")

    criteria = te.Criteria()
    data, extras, provenance, pconfig = setup(args)
    targets: Dict[str, Any] = {}
    verdicts: Dict[str, Any] = {}
    coverage_all: Dict[str, Any] = {}

    for stat in tp.TARGETS:
        train_all, validation, test, grid = per_stat(data, stat)
        if [float(t) for t in grid] != document["threshold_grids"][stat]:
            raise te.FreezeViolation(f"{stat}: the threshold grid has changed since the freeze")
        te.assert_test_identity(document, stat, test)

        model = tp.ProbabilityModel.from_string(
            stat, te.PRIMARY_ARM, model_paths[stat].read_text())
        # The selected calibration is the identity, so the calibrated
        # probability IS the raw one. It is still applied through the
        # calibrator, so the serving path is the path that was measured.
        calibrator = tc.monotone(stat, tc.pp.Calibrator(te.CALIBRATION_METHOD, {}))

        rows = tp.build_rows(test, stat, te.PRIMARY_ARM, grid, extras)
        raw = model.predict(rows)
        p = calibrator.apply(raw)

        # References, fitted on the training split only.
        base_rows = tp.build_rows(train_all, stat, te.PRIMARY_ARM, grid, extras)
        normal = tp.fit_normal_reference(base_rows, tp.l10_of(base_rows, train_all, stat))
        rates = tp.train_rate_reference(base_rows)
        reference = {
            "normal_l10": tp.apply_normal(normal, rows, tp.l10_of(rows, test, stat)),
            "train_rate": tp.apply_train_rate(rates, rows),
        }
        comparisons = {name: tp.clustered_bootstrap(rows, p, q, criteria_reps(), pconfig.seed)
                       for name, q in reference.items()}

        metrics = tc.metrics(rows.y, p, pconfig.calibration_bins)
        monotonicity = tp.monotonicity_audit(model, test, stat, grid, extras)
        monotonicity_calibrated = tc.monotonicity_after(model, calibrator, test, stat, grid, extras)
        over_tiers = te.tier_table(p, rows.y, rows.game_ids, rows.item_keys, criteria)
        under_p, under_y = te.under_view(p, rows.y)
        under_tiers = te.tier_table(under_p, under_y, rows.game_ids, rows.item_keys, criteria)
        coverage = te.threshold_coverage(rows, grid, criteria)
        coverage_all[stat] = coverage
        subgroups = te.subgroup_table(rows, test, grid, p, reference["normal_l10"],
                                      criteria, pconfig.calibration_bins)

        validation_log_loss = document["validation_reference"][stat]["log_loss"]
        decision = te.verdict(
            stat, test_metrics=metrics, validation_log_loss=validation_log_loss,
            comparisons=comparisons, monotonicity=monotonicity_calibrated,
            tiers=over_tiers, subgroups=subgroups, criteria=criteria)
        verdicts[stat] = decision

        targets[stat] = {
            "result_kind": te.RESULT_KIND, "prospective": False,
            "test": {"player_games": len(test), "rows": len(rows), "games": rows.games,
                     "thresholds": len(grid)},
            "metrics": metrics,
            "reliability": tc.reliability(rows.y, p, pconfig.calibration_bins),
            "by_threshold": tc.by_threshold(rows.thresholds, rows.y, raw, p, pconfig.calibration_bins),
            "monotonicity_raw": monotonicity,
            "monotonicity_calibrated": monotonicity_calibrated,
            "tiers_over": over_tiers,
            "tiers_under": under_tiers,
            "comparisons": comparisons,
            "references": {
                "normal_l10": tc.metrics(rows.y, reference["normal_l10"], pconfig.calibration_bins),
                "train_rate": tc.metrics(rows.y, reference["train_rate"], pconfig.calibration_bins),
            },
            "threshold_coverage": coverage,
            "subgroups": subgroups,
            "pts_bias_investigation": bias_probe(rows, p, validation_log_loss, metrics)
            if stat == "pts" else None,
            "validation_reference": document["validation_reference"][stat],
        }

        print(f"\n[{stat}] test {len(test)} pg / {rows.games} games / {len(rows)} rows")
        print(f"   log loss {metrics['log_loss']:.5f}  brier {metrics['brier']:.5f}  "
              f"ece {metrics['ece']:.5f}  (validation {validation_log_loss:.5f})")
        for name, c in comparisons.items():
            print(f"   vs {name:12s} dLL {c['log_loss_difference']:+.5f} "
                  f"CI[{c['log_loss_difference_ci95'][0]:+.5f},{c['log_loss_difference_ci95'][1]:+.5f}]")
        print(f"   monotonicity {monotonicity_calibrated['violations']}/{monotonicity_calibrated['steps']}  "
              f"supported thresholds {len(coverage['supported'])}/{len(grid)}")
        print(f"   VERDICT {decision['verdict']}  fails={decision['fail_reasons']}  "
              f"shortfalls={decision['shortfalls']}")

    serving = te.serving_contract(coverage_all, verdicts)
    readiness = te.prospective_gap()
    readiness["population"] = te.population_representativeness(
        {s: document["split_spans"][s]["train"] for s in tp.TARGETS},
        {s: document["split_spans"][s]["test"] for s in tp.TARGETS},
        coverage_all)
    body = te.manifest(document, recorded, verification, targets, verdicts, serving, readiness)
    body["provenance_at_evaluation"] = provenance

    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "evaluation.json").write_text(json.dumps(body, indent=1, sort_keys=True) + "\n")
    print(f"\nverdicts: { {s: verdicts[s]['verdict'] for s in tp.TARGETS} }")
    print(f"wrote {args.out}")
    return 0


def criteria_reps() -> int:
    return 1000


def bias_probe(rows: tp.Rows, p: np.ndarray, validation_log_loss: float,
               metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Describe the PTS one-sided gap on the holdout. Nothing is fitted to it.

    WP-F.2B.2 found the observed OVER rate above the predicted rate in 9 of
    10 validation bins. This measures whether the same sign appears on the
    holdout and where it concentrates. It deliberately fits no correction:
    a shift estimated on the test split and then scored on it would turn the
    only independent evidence into a training set.
    """
    table = tc.reliability(rows.y, p, 10)["bins"]
    gaps = [row["gap"] for row in table]
    positive = sum(1 for g in gaps if g > 0)
    by_band: Dict[str, Any] = {}
    thresholds = np.asarray(rows.thresholds, dtype=float)
    median = float(np.median(thresholds))
    for name, mask in (("threshold_low", thresholds < median), ("threshold_high", thresholds >= median)):
        by_band[name] = {"rows": int(mask.sum()),
                         "mean_predicted": float(p[mask].mean()),
                         "observed_rate": float(rows.y[mask].mean()),
                         "gap": float(rows.y[mask].mean() - p[mask].mean())}
    return {
        "question": "does the validation-period OVER under-prediction reappear on the holdout?",
        "bins_with_observed_above_predicted": positive,
        "bins": len(gaps),
        "mean_gap": float(np.mean(gaps)),
        "overall_gap": float(rows.y.mean() - p.mean()),
        "by_threshold_band": by_band,
        "fitted_correction": None,
        "why_no_correction": ("a correction estimated on the test split and then measured on it is "
                              "not evidence; the shift must be measured prospectively"),
        "test_vs_validation_log_loss": {"test": metrics["log_loss"],
                                        "validation": validation_log_loss},
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="phase", required=True)
    for name in ("freeze", "evaluate"):
        p = sub.add_parser(name)
        p.add_argument("--warehouse", type=Path, required=True)
        p.add_argument("--oof-minutes", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True, help="must not exist yet")
        if name == "freeze":
            p.add_argument("--models-from", type=Path, required=True,
                           help="the WP-F.2B.2 output directory holding the primary models")
        else:
            p.add_argument("--freeze", type=Path, required=True,
                           help="the freeze directory written by the freeze phase")
    args = parser.parse_args(argv)
    if not args.warehouse.exists():
        raise SystemExit(f"warehouse not found: {args.warehouse}")
    if not args.oof_minutes.exists():
        raise SystemExit(f"out-of-fold minutes not found: {args.oof_minutes}")
    pm.require_lightgbm()
    return do_freeze(args) if args.phase == "freeze" else do_evaluate(args)


if __name__ == "__main__":
    raise SystemExit(main())
