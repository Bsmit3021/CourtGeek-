"""WP-F.2B.2: calibrate the conditional threshold probabilities.

    .venv/bin/python -m backend.scripts.research_threshold_calibration \
        --warehouse WAREHOUSE.sqlite --oof-minutes OOF.csv.gz --out DIR

RESEARCH_ONLY. The probabilities are calibrated on a documented chronological
protocol; they are **not validated**. The validation split already informed
WP-F.2B.1 model selection, so nothing measured on it here is independent
evidence. The test split is never fitted, calibrated or measured. Nothing
written is publishable or may reach an Action Pill.
"""
from __future__ import annotations

import argparse
import datetime as dt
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

from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import threshold_calibration as tc  # noqa: E402
from backend.services.research import threshold_dataset as td  # noqa: E402
from backend.services.research import threshold_probability as tp  # noqa: E402
from backend.scripts.research_threshold_dataset import (  # noqa: E402
    load_items, provenance_of, sha256_file)
from backend.scripts.research_threshold_probability import (  # noqa: E402
    MINUTES_MODEL, audit_oof, read_oof, validation_projections)


def arm_predictions(stat: str, arm: str, train_items, validation, grid, extras,
                    pconfig: tp.Config):
    """Fit one arm exactly as WP-F.2B.1 did, and return the raw probabilities."""
    tp.forbid_test_rows(train_items, pconfig)
    tuning = tp.tune(stat, arm, train_items, grid, extras, pconfig)
    params = pconfig.params(tuning["chosen"]["params"], tp.monotone_constraints(stat, arm))
    rounds = tuning["chosen"]["best_rounds"]
    train_rows = tp.build_rows(train_items, stat, arm, grid, extras)
    model, _ = tp.fit(train_rows, params, rounds)
    vrows = tp.build_rows(validation, stat, arm, grid, extras)
    return model, params, rounds, train_rows, vrows, model.predict(vrows), tuning


def run(args) -> Dict[str, Any]:
    items, info, specs = load_items(args.warehouse)
    config = tc.Config()
    pconfig = config.probability_model
    parts = pb.split(list(items), pconfig.baseline)
    data = pb.datasets(parts)
    oof_minutes = read_oof(args.oof_minutes)
    oof_audit = audit_oof(oof_minutes, parts, args.oof_minutes)

    extras: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in oof_minutes.items()}
    val_union = sorted({i.key: i for s in tp.TARGETS for i in data[s]["validation"]}.values(),
                       key=lambda i: (i.sample.start, i.key))
    extras.update(validation_projections(val_union))

    protocol = tc.build_protocol()
    digest = tc.protocol_sha256(protocol)
    provenance = provenance_of(args.warehouse, specs, None)
    provenance.update({
        "warehouse_integrity": info,
        "oof_minutes": oof_audit,
        "minutes_model_sha256": hashlib.sha256(MINUTES_MODEL.read_bytes()).hexdigest(),
        "threshold_dataset_version": td.VERSION,
        "probability_model_version": tp.VERSION,
        "probability_model_calibrated_flag": tp.CALIBRATED,
    })

    train_end, validation_end = pconfig.baseline.boundaries
    # The model saw training events up to `train_end`, so that is its cutoff;
    # a record can only be issued after it, and before its own tip-off. The
    # embargo puts every validation tip-off at least a day past `train_end`.
    issued_at = (train_end + dt.timedelta(hours=1)).isoformat()
    targets: Dict[str, Any] = {}
    digests: Dict[str, str] = {}

    for stat in tp.TARGETS:
        train_all = td.eligible_items(data[stat]["train"], stat)
        train_oof = [i for i in train_all if i.key in oof_minutes]
        validation = td.eligible_items(data[stat]["validation"], stat)
        test = td.eligible_items(data[stat]["test"], stat)
        grid = td.half_point_grid([i.y(stat) for i in train_all], td.Config())
        digests[stat] = tp.keys_digest(test)
        tc.forbid_test_items(train_all, config)
        tc.forbid_test_items(validation, config)
        starts = {i.key: i.sample.start for i in train_all}

        per_arm: Dict[str, Any] = {}
        for arm in (config.primary_arm, config.comparator_arm):
            fit_items = train_all if tp.arm_cohort(arm) == "all" else train_oof
            model, params, rounds, train_rows, vrows, raw_val, tuning = arm_predictions(
                stat, arm, fit_items, validation, grid, extras, pconfig)

            # --- primary protocol: out-of-fold training probabilities only
            oof = tc.out_of_fold(fit_items, stat, arm, grid, extras, params, rounds, config)
            selection = tc.choose_method(oof, starts, config)
            calibrator = tc.fit_from_out_of_fold(oof, selection["chosen"], config)
            cid = tc.calibrator_id(stat, calibrator, digest)
            cal_val = calibrator.apply(raw_val)

            # --- secondary protocol: early validation fits, late validation measures
            halves = tc.split_by_time(validation, config)
            secondary: Dict[str, Any] = {"available": bool(halves["fit"] and halves["measure"])}
            if secondary["available"]:
                fit_rows = tp.build_rows(halves["fit"], stat, arm, grid, extras)
                meas_rows = tp.build_rows(halves["measure"], stat, arm, grid, extras)
                tc.assert_disjoint_player_games(fit_rows.item_keys, meas_rows.item_keys)
                raw_fit = model.predict(fit_rows)
                raw_meas = model.predict(meas_rows)
                second_map = tc.monotone(stat, tc.fit_map(
                    selection["chosen"], raw_fit, fit_rows.y, config))
                secondary.update({
                    "cut_utc": halves["cut"].isoformat(),
                    "fit_player_games": fit_rows.player_games, "fit_rows": len(fit_rows),
                    "measure_player_games": meas_rows.player_games, "measure_rows": len(meas_rows),
                    "map": second_map.to_json(),
                    "measured": tc.before_after(meas_rows.y, raw_meas,
                                                second_map.apply(raw_meas), config.calibration_bins),
                    "oof_map_on_the_same_rows": tc.before_after(
                        meas_rows.y, raw_meas, calibrator.apply(raw_meas), config.calibration_bins),
                    "independent": False,
                })

            # --- references and uncertainty, on the arm-independent validation rows
            base_rows = tp.build_rows(train_all, stat, "no_minutes_all_train", grid, extras)
            normal = tp.fit_normal_reference(base_rows, tp.l10_of(base_rows, train_all, stat))
            ref = tp.apply_normal(normal, vrows, tp.l10_of(vrows, validation, stat))
            comparisons = {
                "calibrated_vs_uncalibrated": tp.clustered_bootstrap(
                    vrows, cal_val, raw_val, config.bootstrap_reps, config.seed),
                "calibrated_vs_normal_l10": tp.clustered_bootstrap(
                    vrows, cal_val, ref, config.bootstrap_reps, config.seed),
                "uncalibrated_vs_normal_l10": tp.clustered_bootstrap(
                    vrows, raw_val, ref, config.bootstrap_reps, config.seed),
            }

            per_arm[arm] = {
                "role": "primary" if arm == config.primary_arm else "research comparator",
                "inputs": list(model.names),
                "monotone_constraints": list(model.constraints),
                "rounds": rounds,
                "tuning_criterion": tuning["criterion"],
                "training": {"player_games": train_rows.player_games, "rows": len(train_rows),
                             "games": train_rows.games},
                "out_of_fold": {
                    "player_games": oof.player_games, "rows": len(oof),
                    "folds": [{k: v for k, v in f.items()} for f in oof.fold_report],
                    "fold_count": len(oof.fold_report),
                    "reads_validation": False,
                },
                "selection": selection,
                "calibrator": {"id": cid, **calibrator.to_json()},
                "validation": tc.before_after(vrows.y, raw_val, cal_val, config.calibration_bins),
                "validation_by_threshold": tc.by_threshold(
                    vrows.thresholds, vrows.y, raw_val, cal_val, config.calibration_bins),
                "validation_independent": False,
                "monotonicity_before": tp.monotonicity_audit(model, validation, stat, grid, extras),
                "monotonicity_after": tc.monotonicity_after(
                    model, calibrator, validation, stat, grid, extras),
                "per_threshold_alternative": tc.per_threshold_crossings(vrows, raw_val, config),
                "references": {"normal_l10": {**normal, "validation": tc.metrics(
                    vrows.y, ref, config.calibration_bins)}},
                "comparisons": comparisons,
                "grouping": {"unit": "game", "validation_games": vrows.games,
                             "validation_player_games": vrows.player_games,
                             "validation_rows": len(vrows)},
                "secondary_protocol": secondary,
            }

            if arm == config.primary_arm:
                contract = contract_sample(
                    validation, stat, grid, vrows, cal_val, cid, selection["chosen"],
                    train_end, issued_at, digest, calibrator)
                per_arm[arm]["prediction_contract"] = contract
                if args.models:
                    out = args.out / stat
                    out.mkdir(parents=True, exist_ok=True)
                    (out / f"model_{arm}.txt").write_text(model.to_string())
                    (out / f"calibrator_{arm}.json").write_text(
                        json.dumps({"id": cid, **calibrator.to_json()}, indent=1, sort_keys=True) + "\n")

        targets[stat] = {
            "thresholds": len(grid), "grid": list(grid),
            "train_eligible": len(train_all), "train_with_projection": len(train_oof),
            "validation_eligible": len(validation), "test_eligible": len(test),
            "arms": per_arm,
        }

        primary = per_arm[config.primary_arm]
        before = primary["validation"]["before"]
        after = primary["validation"]["after"]
        mono = primary["monotonicity_after"]
        print(f"[{stat}] grid {len(grid)}  val player-games {len(validation)}  "
              f"method {primary['calibrator']['method']}")
        print(f"   before  logloss {before['log_loss']:.5f}  brier {before['brier']:.5f}  "
              f"ece {before['ece']:.4f}")
        print(f"   after   logloss {after['log_loss']:.5f}  brier {after['brier']:.5f}  "
              f"ece {after['ece']:.4f}")
        print(f"   monotone {mono['monotone']} ({mono['violations']}/{mono['steps']})  "
              f"per-threshold alternative crossings "
              f"{primary['per_threshold_alternative']['crossings']}")

    return tc.manifest(protocol, provenance, targets, digests, config)


def contract_sample(validation, stat, grid, vrows, calibrated, cid, method,
                    train_end, issued_at, protocol_digest, calibrator) -> Dict[str, Any]:
    """Build the contract rows for a handful of player-games and check them.

    The whole validation split would be a large artifact for no extra
    evidence, so a deterministic sample is built, every row checked, and the
    first row shown. The structure is what WP-F.3 would consume; nothing is
    published.
    """
    by_item: Dict[Any, List[float]] = {}
    for idx, key in enumerate(vrows.item_keys):
        by_item.setdefault(key, []).append(float(calibrated[idx]))
    sample = sorted(validation, key=lambda i: (i.sample.start, i.key))[:25]
    probabilities = {(i.sample.game_id, i.sample.athlete_id): by_item[i.key]
                     for i in sample if i.key in by_item}
    provenance = {"protocol_sha256": protocol_digest, "calibration_method": method,
                  "fit_data": "out-of-fold training probabilities only"}
    rows = tc.build_predictions(
        sample, stat, grid, probabilities,
        model_id=f"{tp.VERSION}:no_minutes_all_train", model_version=tp.VERSION,
        calibrator_id=cid, calibration_method=method,
        training_cutoff_utc=train_end.isoformat(), issued_at_utc=issued_at,
        provenance=provenance)
    unique = tc.select_unique(rows)
    # Each record is checked against its OWN tip-off, not the sample's latest:
    # a record that is pregame for one game may be a postdiction for another.
    tipoffs = {i.sample.game_id: i.sample.start for i in sample}
    for row in rows:
        tc.assert_timestamps(row, tipoffs[row.game_id].isoformat())
    return {"rows": len(rows), "unique_identities": len(unique),
            "player_games": len(probabilities),
            "ambiguity_rule": "two origins for one identity raise AmbiguousPrediction",
            "expected_value": "absent: no independently generated conditional projection is wired in",
            "releasable": False,
            "release_blockers": tc.release_blockers(rows[0]) if rows else [],
            "example": rows[0].to_json() if rows else None}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--warehouse", type=Path, required=True)
    parser.add_argument("--oof-minutes", type=Path, required=True,
                        help="Step 8C.2 oof_minutes.csv.gz; audited before use")
    parser.add_argument("--out", type=Path, required=True, help="must not exist yet")
    parser.add_argument("--models", action="store_true", help="also write the boosters and maps")
    args = parser.parse_args(argv)
    if not args.warehouse.exists():
        raise SystemExit(f"warehouse not found: {args.warehouse}")
    if not args.oof_minutes.exists():
        raise SystemExit(f"out-of-fold minutes not found: {args.oof_minutes}")
    pm.require_lightgbm()
    args.out.mkdir(parents=True, exist_ok=False)
    manifest = run(args)
    (args.out / "calibration.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
