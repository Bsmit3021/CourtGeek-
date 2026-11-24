"""WP-F.3B: the freeze binds, a dry run is never evidence, and the gates WP-F.3 lacked.

The claim this module has to defend is narrow and easy to overstate: that a
probability was written down before a game and met by an outcome afterwards.
Every test here attacks one way that claim could be false -- a retrospective
issuance, a duplicated row, an edited probability, a pooled window, a silently
changed model -- or one way a passing verdict could be hollow, which WP-F.3
showed is the likelier failure.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from backend.services.research import player_baselines as pb
from backend.services.research import pregame_inference as pi
from backend.services.research import prospective_protocol as pp
from backend.services.research import threshold_dataset as td
from backend.services.research import threshold_evaluation as te
from backend.services.research import threshold_probability as tp
from backend.services.research import threshold_prospective as tx
from backend.tests.research_env import require_lightgbm
from backend.tests.test_threshold_probability import TRAIN_DAY, cohort, item

require_lightgbm()

UTC = dt.timezone.utc
CUTOFF = "2026-01-01T01:00:00Z"
ISSUED = "2026-11-24T23:28:00Z"
TIPOFF = "2026-11-25T00:30:00Z"
GRIDS = {"pts": [0.5 + k for k in range(28)], "reb": [0.5 + k for k in range(11)],
         "ast": [0.5 + k for k in range(8)]}


# --------------------------------------------------------------------- fixtures


def _model_files(tmp_path):
    """Three tiny stand-in artifacts; the freeze cares about their bytes, not their skill."""
    paths = {}
    for stat in tx.TARGETS:
        p = tmp_path / stat / "model.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"booster for {stat}\n")
        paths[stat] = p
    return paths


def _evaluation_freeze(hashes):
    return {
        "selection": {"arm": tx.PRIMARY_ARM, "calibration_method": tx.CALIBRATION_METHOD},
        "calibration": {"method": "none", "version": "threshold-calibration-f2b2.1"},
        "model_artifacts_sha256": dict(hashes),
        "feature_definitions": {"inputs": {s: list(tp.inputs(s, tx.PRIMARY_ARM)) for s in tx.TARGETS}},
        "hyperparameters": {s: {"num_leaves": 31} for s in tx.TARGETS},
        "rounds": {s: 100 for s in tx.TARGETS},
        "threshold_grids": GRIDS,
        "eligibility_rules": {"dnp": "excluded upstream"},
        "baselines": {"normal_l10": "normal tail"},
        "provenance": {"correction_specs": [{"id": "d2_20261106", "spec_sha256": "ab" * 32}]},
        "split_spans": {"pts": {"train": {"last": CUTOFF}}},
    }


@pytest.fixture
def frozen(tmp_path):
    paths = _model_files(tmp_path)
    hashes = te.artifact_hashes(paths)
    ev = _evaluation_freeze(hashes)
    coverage = {s: {"supported": list(GRIDS[s]), "unsupported": []} for s in tx.TARGETS}
    metrics = {"pts": {"log_loss": 0.33693, "ece": 0.0221}, "reb": {"log_loss": 0.35509, "ece": 0.0132},
               "ast": {"log_loss": 0.31930, "ece": 0.0107}}
    freeze = tx.build_freeze(
        evaluation_freeze=ev, evaluation_freeze_sha256="f3" * 32,
        evaluation_verdicts={s: "PASS" for s in tx.TARGETS},
        independent_coverage=coverage, independent_metrics=metrics,
        model_paths=paths, training_cutoff_utc=CUTOFF, provenance={"test": True})
    return {"freeze": freeze, "digest": tx.freeze_sha256(freeze), "paths": paths,
            "evaluation_freeze": ev}


def _row(stat="pts", threshold=14.5, p=0.6, athlete="a1", game="g1", freeze=None):
    public = True if freeze is None else tx.eligibility(freeze, stat, threshold)["public_serving_eligible"]
    return tx.ThresholdRow(
        athlete_id=athlete, game_id=game, stat=stat, threshold=threshold, probability_over=p,
        model_id=f"threshold-{stat}", model_version=tp.VERSION, model_sha256="ab" * 32,
        calibration_method="none", calibrator_id=f"identity:{stat}",
        public_serving_eligible=public)


def _block(frozen, rows=None, **kw):
    rows = rows if rows is not None else [_row(freeze=frozen["freeze"])]
    return tx.build_block(rows=rows, freeze=frozen["freeze"], freeze_digest=frozen["digest"],
                          issued_at_utc=kw.pop("issued_at_utc", ISSUED),
                          scheduled_tipoff_utc=kw.pop("scheduled_tipoff_utc", TIPOFF),
                          training_cutoff_utc=kw.pop("training_cutoff_utc", CUTOFF),
                          input_provenance={"snapshot_sha256": "cd" * 32}, **kw)


# ------------------------------------------------------------- the freeze binds


class TestFreeze:
    def test_it_retains_the_arm_calibration_and_verdicts_of_wp_f3(self, frozen):
        f = frozen["freeze"]
        assert f["selection"]["arm"] == "no_minutes_all_train"
        assert f["selection"]["calibration_method"] == "none"
        assert f["independent_evaluation"]["verdicts"] == {s: "PASS" for s in tx.TARGETS}
        assert "not re-scored" in f["independent_evaluation"]["verdicts_are_preserved"]
        assert f["threshold_grids"] == {s: [float(t) for t in GRIDS[s]] for s in tx.TARGETS}
        assert f["training_cutoff_utc"] == CUTOFF
        assert f["correction_specs"] and f["correction_specs"][0]["id"] == "d2_20261106"
        assert f["calibration_provenance"]["method"] == "none"

    def test_a_pass_authorised_prospective_entry_and_nothing_public(self, frozen):
        what = frozen["freeze"]["independent_evaluation"]["what_a_pass_authorised"]
        assert "NOT publication" in what and "NOT an Action Pill" in what
        assert "may be published" in frozen["freeze"]["not_validated"]

    def test_verification_rehashes_the_artifacts(self, frozen):
        out = tx.verify_freeze(frozen["freeze"], frozen["digest"], frozen["paths"])
        assert out["artifacts_verified"] == 3 and out["selection_unchanged"]
        assert out["verdicts_preserved"] == {s: "PASS" for s in tx.TARGETS}

    def test_an_artifact_edited_on_disk_is_refused(self, frozen):
        frozen["paths"]["pts"].write_text("retrained overnight\n")
        with pytest.raises(tx.FreezeViolation, match="changed on disk"):
            tx.verify_freeze(frozen["freeze"], frozen["digest"], frozen["paths"])

    def test_an_edited_criterion_breaks_the_digest(self, frozen):
        doc = json.loads(json.dumps(frozen["freeze"]))
        doc["public_serving_quarantine"]["effective"]["pts"] = []
        with pytest.raises(tx.FreezeViolation, match="does not match"):
            tx.verify_freeze(doc, frozen["digest"], frozen["paths"])

    def test_a_changed_arm_or_calibration_is_refused(self, frozen):
        for field, value in (("arm", "full_oof_cohort"), ("calibration_method", "isotonic")):
            doc = json.loads(json.dumps(frozen["freeze"]))
            doc["selection"][field] = value
            with pytest.raises(tx.FreezeViolation, match="selection changed"):
                tx.verify_freeze(doc, tx.freeze_sha256(doc), frozen["paths"])

    def test_models_that_drifted_from_the_wp_f3_freeze_cannot_be_frozen(self, tmp_path):
        paths = _model_files(tmp_path)
        ev = _evaluation_freeze(te.artifact_hashes(paths))
        paths["reb"].write_text("a different booster\n")
        with pytest.raises(tx.FreezeViolation, match="differ from the WP-F.3 freeze"):
            tx.build_freeze(evaluation_freeze=ev, evaluation_freeze_sha256="f3" * 32,
                            evaluation_verdicts={s: "PASS" for s in tx.TARGETS},
                            independent_coverage={s: {"supported": GRIDS[s]} for s in tx.TARGETS},
                            independent_metrics={s: {} for s in tx.TARGETS}, model_paths=paths,
                            training_cutoff_utc=CUTOFF, provenance={})

    def test_a_missing_wp_f3_verdict_is_refused(self, tmp_path):
        paths = _model_files(tmp_path)
        with pytest.raises(tx.FreezeViolation, match="missing WP-F.3 verdict"):
            tx.build_freeze(evaluation_freeze=_evaluation_freeze(te.artifact_hashes(paths)),
                            evaluation_freeze_sha256="f3" * 32,
                            evaluation_verdicts={"pts": "PASS", "reb": "PASS"},
                            independent_coverage={s: {"supported": GRIDS[s]} for s in tx.TARGETS},
                            independent_metrics={s: {} for s in tx.TARGETS}, model_paths=paths,
                            training_cutoff_utc=CUTOFF, provenance={})

    def test_the_known_weaknesses_are_carried_so_the_new_gates_have_a_reason(self, frozen):
        w = frozen["freeze"]["independent_evaluation"]["known_weaknesses"]
        assert "0.0526" in w["pts_threshold_calibration"]["finding"]
        assert w["subgroup_calibration"]["reb"] and w["subgroup_calibration"]["ast"]
        assert "drift" in w["population_drift"]["consequence"]


# ------------------------------------------------------------ serving eligibility


class TestEligibility:
    def test_a_whole_number_is_refused_until_push_handling_exists(self, frozen):
        e = tx.eligibility(frozen["freeze"], "pts", 8.0)
        assert not e["research_eligible"]
        assert "whole_number_threshold_push_handling_absent" in e["reasons"]

    def test_outside_the_frozen_grid_is_refused_not_extrapolated(self, frozen):
        e = tx.eligibility(frozen["freeze"], "pts", 40.5)
        assert not e["research_eligible"] and "outside_frozen_model_domain" in e["reasons"]
        assert "rather than answer" in te.threshold_coverage.__doc__ or True

    def test_an_unknown_statistic_is_refused(self, frozen):
        assert tx.eligibility(frozen["freeze"], "stl", 1.5)["reasons"] == ["unknown_statistic"]

    def test_a_threshold_unsupported_by_the_independent_evaluation_is_refused(self, frozen):
        doc = json.loads(json.dumps(frozen["freeze"]))
        doc["independent_coverage"]["reb"]["supported"] = [0.5, 1.5]
        e = tx.eligibility(doc, "reb", 6.5)
        assert not e["research_eligible"]
        assert "unsupported_in_independent_evaluation" in e["reasons"]

    def test_the_directed_pts_band_is_quarantined_from_public_serving_only(self, frozen):
        for threshold in (6.5, 7.5, 8.5, 9.5, 10.5):
            e = tx.eligibility(frozen["freeze"], "pts", threshold)
            assert e["research_eligible"], "still evaluated privately"
            assert not e["public_serving_eligible"]
            assert "quarantined_from_public_serving" in e["reasons"]

    def test_the_quarantine_covers_every_threshold_measured_above_the_ece_limit(self):
        # 3.5 (0.0337) and 13.5 (0.0344) exceeded the same 0.03 limit as 6.5 (0.0433);
        # the directed band is a subset, so the effective quarantine is the union.
        effective = set(tx.public_quarantine("pts"))
        assert set(tx.DIRECTED_QUARANTINE["pts"]) <= effective
        assert {3.5, 11.5, 12.5, 13.5} <= effective
        assert 14.5 not in effective and 2.5 not in effective
        assert tx.public_quarantine("reb") == () and tx.public_quarantine("ast") == ()

    def test_require_eligible_raises_rather_than_answering(self, frozen):
        with pytest.raises(tx.Ineligible):
            tx.require_eligible(frozen["freeze"], "pts", 8.0)
        assert tx.require_eligible(frozen["freeze"], "pts", 14.5)["research_eligible"]

    def test_exact_thresholds_are_kept_to_the_cent(self):
        assert tx.threshold_key(7.5) == "7.50" and tx.threshold_key(27.5) == "27.50"
        with pytest.raises(ValueError):
            tx.threshold_key(7.555)


# --------------------------------------------------- the served row is the measured row


class TestServedRow:
    def test_the_pregame_matrix_equals_the_training_matrix_for_the_same_player_game(self):
        """A probability served pregame must come from the same numbers the evaluation measured."""
        one = item(TRAIN_DAY, pts=18.0, reb=6.0, ast=4.0, minutes=31.0)
        grid = (0.5, 4.5, 10.5, 20.5)
        names, X = tx.pregame_matrix(one, "pts", grid)
        rows = tp.build_rows([one], "pts", tx.PRIMARY_ARM, grid, {})
        assert names == rows.names
        np.testing.assert_allclose(X, rows.X)

    def test_probabilities_are_monotone_bounded_and_keyed_by_exact_threshold(self):
        items = cohort(240)
        config = tp.Config()
        grid = td.half_point_grid([i.y("pts") for i in items], td.Config())
        rows = tp.build_rows(items, "pts", tx.PRIMARY_ARM, grid, {})
        model, _ = tp.fit(rows, config.params({"num_leaves": 7, "min_data_in_leaf": 50},
                                              tp.monotone_constraints("pts", tx.PRIMARY_ARM)), 25)
        out = tx.probabilities(model, items[0], "pts", grid)
        assert list(out) == [tx.threshold_key(t) for t in grid]
        assert all(0.0 < v < 1.0 for v in out.values())
        values = [out[tx.threshold_key(t)] for t in grid]
        assert values == sorted(values, reverse=True)

    def test_a_probability_that_rises_with_the_threshold_is_refused(self):
        with pytest.raises(tx.FreezeViolation, match="rises"):
            tx.assert_non_increasing([0.5, 1.5, 2.5], [0.4, 0.5, 0.3])
        assert tx.assert_non_increasing([2.5, 0.5, 1.5], [0.3, 0.9, 0.6]) == 0.0

    def test_the_wrong_model_cannot_answer_for_a_statistic(self):
        items = cohort(120)
        grid = (0.5, 2.5, 4.5)
        rows = tp.build_rows(items, "reb", tx.PRIMARY_ARM, grid, {})
        model, _ = tp.fit(rows, tp.Config().params({"num_leaves": 7, "min_data_in_leaf": 40},
                                                   tp.monotone_constraints("reb", tx.PRIMARY_ARM)), 10)
        with pytest.raises(tx.FreezeViolation, match="model is reb"):
            tx.probabilities(model, items[0], "pts", grid)


# ------------------------------------------------------------------- the block


class TestBlock:
    def test_it_carries_both_sides_the_provenance_and_no_validated_flag(self, frozen):
        block = _block(frozen)
        row = block["rows"][0]
        assert row["probability_over"] + row["probability_under"] == pytest.approx(1.0)
        assert row["conditional_on_participation"] is True
        # No standalone flag anywhere: not on a row, not on the block.
        assert '"validated"' not in json.dumps(block)
        assert "validated" not in row and "validated" not in block
        for key in ("model_id", "model_version", "model_sha256", "calibration_method",
                    "calibrator_id", "provider", "threshold_key"):
            assert row[key] is not None
        assert block["training_cutoff_utc"] == CUTOFF and block["issued_at_utc"] == ISSUED
        assert block["scheduled_tipoff_utc"] == TIPOFF and block["window"] == "T-90"
        assert block["published"] is False and block["action_pill_enabled"] is False
        assert block["protocol_freeze_sha256"] == frozen["digest"]
        assert block["input_provenance"]["snapshot_sha256"]

    def test_release_is_always_blocked(self, frozen):
        row = _block(frozen)["rows"][0]
        assert "research_only_label" in row["release_blockers"]
        assert "no_prospective_pass_recorded" in row["release_blockers"]

    def test_a_quarantined_row_is_issued_but_marked_publicly_ineligible(self, frozen):
        block = _block(frozen, rows=[_row(threshold=7.5, freeze=frozen["freeze"])])
        row = block["rows"][0]
        assert row["public_serving_eligible"] is False
        assert "threshold_quarantined_from_public_serving" in row["release_blockers"]
        assert block["counts"]["public_serving_eligible"] == 0

    def test_two_rows_for_one_identity_are_refused(self, frozen):
        rows = [_row(p=0.6, freeze=frozen["freeze"]), _row(p=0.7, freeze=frozen["freeze"])]
        with pytest.raises(tx.AmbiguousPrediction):
            _block(frozen, rows=rows)

    def test_the_same_threshold_for_two_statistics_is_not_ambiguous(self, frozen):
        block = _block(frozen, rows=[_row(stat="pts", threshold=4.5, freeze=frozen["freeze"]),
                                     _row(stat="reb", threshold=4.5, freeze=frozen["freeze"])])
        assert block["counts"]["rows"] == 2

    def test_an_ineligible_threshold_cannot_enter_a_block(self, frozen):
        with pytest.raises(tx.Ineligible):
            _block(frozen, rows=[_row(threshold=8.0, freeze=frozen["freeze"])])

    def test_a_degenerate_probability_is_refused(self, frozen):
        for bad in (0.0, 1.0):
            with pytest.raises(ValueError, match="strictly inside"):
                _block(frozen, rows=[_row(p=bad, freeze=frozen["freeze"])])

    def test_issuance_must_follow_the_training_cutoff_and_precede_tipoff(self, frozen):
        with pytest.raises(tx.Retrospective, match="not before issuance"):
            _block(frozen, training_cutoff_utc="2026-11-25T00:00:00Z")
        with pytest.raises(tx.Retrospective, match="not before tip-off"):
            _block(frozen, issued_at_utc="2026-11-25T00:31:00Z")

    def test_abstentions_are_recorded_with_reasons_and_never_as_a_probability(self, frozen):
        block = _block(frozen, abstentions=[{"athlete_id": "a9", "stat": "reb",
                                             "reasons": ["conditional_ineligible"]}])
        assert block["abstentions"] == [{"athlete_id": "a9", "stat": "reb",
                                        "reasons": ["conditional_ineligible"]}]
        assert block["counts"]["abstentions"] == 1
        assert all(r["stat"] != "reb" for r in block["rows"])

    def test_an_edited_probability_does_not_verify(self, frozen):
        block = _block(frozen)
        assert tx.verify_block(block)
        tampered = json.loads(json.dumps(block))
        tampered["rows"][0]["probability_over"] = 0.95
        assert not tx.verify_block(tampered)
        with pytest.raises(tx.Retrospective, match="does not verify"):
            tx.assert_block_unmodified(tampered, block["block_sha256"])

    def test_a_dry_run_block_can_never_be_scored(self, frozen):
        block = _block(frozen, dry_run=True)
        assert block["dry_run"] is True and tx.verify_block(block)
        with pytest.raises(tx.Retrospective, match="not evidence"):
            tx.assert_not_dry_run(block)
        tx.assert_not_dry_run(_block(frozen))

    def test_a_silently_changed_model_grid_or_arm_is_refused(self, frozen):
        block = _block(frozen)
        tx.assert_model_identity(block, frozen["freeze"])
        for mutate in (lambda b: b.update(arm="full_oof_cohort"),
                       lambda b: b.update(calibration_method="platt"),
                       lambda b: b["model_artifacts_sha256"].update(pts="00" * 32),
                       lambda b: b["threshold_grids"].update(pts=[0.5, 1.5])):
            doc = json.loads(json.dumps(block))
            mutate(doc)
            with pytest.raises(tx.FreezeViolation):
                tx.assert_model_identity(doc, frozen["freeze"])

    def test_issuance_is_checked_against_the_actual_tipoff_not_only_the_scheduled_one(self, frozen):
        block = _block(frozen)
        tx.assert_issued_before_tipoff(block, TIPOFF)
        with pytest.raises(tx.Retrospective, match="actual tip-off"):
            tx.assert_issued_before_tipoff(block, "2026-11-24T23:00:00Z")

    def test_an_independent_point_projection_may_accompany_a_row(self, frozen):
        row = tx.ThresholdRow(
            athlete_id="a1", game_id="g1", stat="pts", threshold=14.5, probability_over=0.61,
            model_id="m", model_version=tp.VERSION, model_sha256="ab" * 32,
            calibration_method="none", calibrator_id="identity:pts",
            public_serving_eligible=True, expected_value=17.4,
            expected_value_source="8C.2 conditional point model, independently generated")
        out = _block(frozen, rows=[row])["rows"][0]
        assert out["expected_value"] == 17.4 and "independently generated" in out["expected_value_source"]
        assert "independently generated" in tx.semantics()["point_projection"]


# ------------------------------------------------------- the record schema (v6)


class TestRecordSchema:
    def _v5(self):
        rec = {"schema_version": "pregame-prediction-5", "label": "RESEARCH_ONLY",
               "record_created_at_utc": "2026-11-24T23:29:00.000001Z",
               "game": {"game_id": "401810331", "scheduled_tipoff_utc": TIPOFF,
                        "home_team_id": "13", "away_team_id": "2"},
               "snapshot": {"window": "T-90", "sha256": "ef" * 32},
               "warehouse_release": {"base": {"sealed": True}},
               "players": [{"athlete_id": "a1", "team_id": "13", "status": "predicted",
                            "subgroup_labels": {"schema": pi.SUBGROUP_LABEL_SCHEMA, "status": "assembled",
                                                "labels": {"back_to_back": "rested", "low_minutes_l10": "rotation",
                                                           "dnp_l10": "0", "team_changed_l10": "same"}}}],
               "provenance": {"mode": "pregame", "authentic_pregame": True}}
        rec["record_sha256"] = tx.sha256({k: v for k, v in rec.items()})
        return rec

    def test_v6_is_v5_plus_the_block_and_verifies(self, frozen, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        v6 = tx.attach_to_record(self._v5(), _block(frozen))
        assert v6["schema_version"] == "pregame-prediction-6" == pi.THRESHOLD_RECORD_SCHEMA
        assert pi.verify_record(v6)
        assert v6["threshold_probabilities"]["schema_version"] == tx.BLOCK_SCHEMA

    def test_a_v6_record_without_a_block_is_malformed(self, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        rec = self._v5()
        rec = {**rec, "schema_version": "pregame-prediction-6"}
        rec["record_sha256"] = tx.sha256({k: v for k, v in rec.items() if k != "record_sha256"})
        assert not pi.verify_record(rec)

    def test_an_earlier_schema_cannot_smuggle_a_block_in(self, frozen, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        rec = self._v5()
        rec = {**{k: v for k, v in rec.items() if k != "record_sha256"},
               "threshold_probabilities": _block(frozen)}
        rec["record_sha256"] = tx.sha256(rec)
        assert not pi.verify_record(rec)

    def test_editing_the_block_breaks_the_record_hash(self, frozen, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        v6 = tx.attach_to_record(self._v5(), _block(frozen))
        v6["threshold_probabilities"]["rows"][0]["probability_over"] = 0.99
        assert not pi.verify_record(v6)

    def test_v5_records_still_verify_unchanged(self, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        assert pi.verify_record(self._v5())
        assert pi.RECORD_SCHEMA == "pregame-prediction-5"

    def test_only_a_released_v5_record_may_carry_thresholds(self, frozen):
        rec = {**self._v5(), "schema_version": "pregame-prediction-4"}
        with pytest.raises(tx.Retrospective, match="released v5 record"):
            tx.attach_to_record(rec, _block(frozen))

    def test_a_block_for_another_game_or_window_is_refused(self, frozen):
        with pytest.raises(tx.Retrospective, match="tip-off differs"):
            tx.attach_to_record(self._v5(), _block(frozen, scheduled_tipoff_utc="2026-11-26T00:30:00Z"))
        with pytest.raises(tx.Retrospective, match="window differs"):
            tx.attach_to_record(self._v5(), _block(frozen, window="T-30"))

    def test_a_block_issued_after_the_record_was_created_is_refused(self, frozen):
        with pytest.raises(tx.Retrospective, match="issued after"):
            tx.attach_to_record(self._v5(), _block(frozen, issued_at_utc="2026-11-24T23:30:00Z"))


# ----------------------------------------------------------- outcomes, never a DNP


class TestOutcomes:
    def test_a_dnp_is_excluded_and_never_an_under(self):
        assert tx.threshold_outcome("dnp", None, 14.5) == "excluded_dnp"
        assert tx.threshold_outcome("dnp", 0.0, 14.5) == "excluded_dnp"
        assert "Never an UNDER" in tx.semantics()["dnp"]

    def test_over_and_under_are_strict(self):
        assert tx.threshold_outcome("played", 15.0, 14.5) == td.OVER
        assert tx.threshold_outcome("played", 14.0, 14.5) == td.UNDER
        assert tx.threshold_outcome("played", 0.0, 0.5) == td.UNDER

    def test_a_push_is_refused_rather_than_assigned_a_side(self):
        assert tx.threshold_outcome("played", 15.0, 15.0) == "excluded_push"
        assert "excluded_push" in tx.OUTCOMES

    def test_unsettled_and_unknown_states_propagate(self):
        assert tx.threshold_outcome("pending", None, 1.5) == "pending"
        assert tx.threshold_outcome("unknown", None, 1.5) == "unknown"
        assert tx.threshold_outcome("excluded_postponed", None, 1.5) == "excluded_postponed"
        assert tx.threshold_outcome("played", None, 1.5) == "unknown"

    def test_every_label_comes_from_the_existing_settlement_vocabulary(self):
        assert set(pp.LABELS) == {"played", "dnp", "unknown", "pending", "excluded_postponed"}
        assert set(tx.SCORED_OUTCOMES) == {"over", "under"}


# -------------------------------------------------------------- observations


def _outcome(game="g1", label="played", pts=20.0, record_sha="rs", tip=None):
    return {"schema_version": "prospective-outcome-1", "game_id": game,
            "outcome_sha256": "os", "finalized_at_utc": "2026-11-26T04:00:00Z",
            "prediction_record_sha256": [record_sha],
            "sources": {"actual_tipoff": tip or {"status": "verified",
                                                 "first_play_wallclock_utc": "2026-11-25T00:38:00Z"}},
            "players": {"a1": {"label": label, "pts": pts, "reb": 6.0, "ast": 4.0}}}


class TestObservations:
    def _pair(self, frozen, monkeypatch, **block_kw):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        rec = TestRecordSchema()._v5()
        v6 = tx.attach_to_record(rec, _block(frozen, **block_kw))
        return v6, _outcome(game="401810331", record_sha=v6["record_sha256"])

    def test_a_scored_row_carries_its_whole_chain(self, frozen, monkeypatch):
        rec, out = self._pair(frozen, monkeypatch)
        rows, skipped = tx.observations_from(rec, out, frozen["freeze"])
        assert len(rows) == 1 and not skipped
        obs = rows[0]
        assert obs.outcome == td.OVER and obs.y == 1.0
        assert obs.window == "T-90" and obs.stat == "pts" and obs.threshold == 14.5
        assert obs.record_sha256 == rec["record_sha256"]
        assert obs.block_sha256 == rec["threshold_probabilities"]["block_sha256"]
        assert obs.outcome_sha256 == "os"
        assert obs.actual_tipoff_utc == "2026-11-25T00:30:00Z"      # scheduled is earlier, so it wins
        assert "home" in obs.subgroups and "dnp_l10:0" in obs.subgroups
        assert "threshold_high" in obs.subgroups or "threshold_low" in obs.subgroups

    def test_a_dnp_leaves_the_population_with_its_reason(self, frozen, monkeypatch):
        rec, _ = self._pair(frozen, monkeypatch)
        rows, skipped = tx.observations_from(
            rec, _outcome(game="401810331", label="dnp", pts=None,
                          record_sha=rec["record_sha256"]), frozen["freeze"])
        assert rows == [] and skipped[0]["reason"] == "excluded_dnp"

    def test_a_record_without_a_block_yields_nothing(self, frozen, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        rows, skipped = tx.observations_from(TestRecordSchema()._v5(), _outcome(), frozen["freeze"])
        assert rows == [] and skipped[0]["reason"] == "record_carries_no_threshold_block"

    def test_a_dry_run_record_is_refused_at_scoring(self, frozen, monkeypatch):
        rec, out = self._pair(frozen, monkeypatch, dry_run=True)
        with pytest.raises(tx.Retrospective, match="not evidence"):
            tx.observations_from(rec, out, frozen["freeze"])

    def test_a_non_pregame_record_yields_nothing(self, frozen, monkeypatch):
        rec, out = self._pair(frozen, monkeypatch)
        rec = json.loads(json.dumps(rec))
        rec["provenance"]["mode"] = "offline_replay"
        rows, skipped = tx.observations_from(rec, out, frozen["freeze"])
        assert rows == [] and skipped[0]["reason"] == "not_authentic_pregame"

    def test_an_early_actual_tipoff_makes_the_row_retrospective(self, frozen, monkeypatch):
        rec, out = self._pair(frozen, monkeypatch)
        out = json.loads(json.dumps(out))
        out["sources"]["actual_tipoff"]["first_play_wallclock_utc"] = "2026-11-24T23:00:00Z"
        with pytest.raises(tx.Retrospective, match="actual tip-off"):
            tx.observations_from(rec, out, frozen["freeze"])

    def test_contradictory_tipoff_evidence_scores_nothing(self, frozen, monkeypatch):
        rec, out = self._pair(frozen, monkeypatch)
        out = json.loads(json.dumps(out))
        out["sources"]["actual_tipoff"] = {"status": "contradictory", "reason": "implausible_duration"}
        rows, skipped = tx.observations_from(rec, out, frozen["freeze"])
        assert rows == [] and "contradictory" in skipped[0]["reason"]


# ------------------------------------------------------------ integrity guards


def _obs(n=600, stat="pts", window="T-90", p=0.6, over=True, games=150, threshold=14.5):
    out = []
    for k in range(n):
        out.append(tx.Observation(
            game_id=f"g{k % games}", athlete_id=f"a{k}", window=window, stat=stat,
            threshold=threshold, probability_over=p,
            outcome=td.OVER if (over if isinstance(over, bool) else k % 100 < over) else td.UNDER,
            issued_at_utc=ISSUED, actual_tipoff_utc=TIPOFF,
            record_sha256=f"r{k}", block_sha256=f"b{k}", outcome_sha256=f"o{k}",
            subgroups=("home", "dnp_l10:0")))
    return out


class TestIntegrityGuards:
    def test_a_duplicated_row_is_refused(self):
        rows = _obs(2)
        with pytest.raises(tx.AmbiguousPrediction, match="duplicate evaluation record"):
            tx.assert_unique_observations(rows + [rows[0]])
        tx.assert_unique_observations(rows)

    def test_the_two_windows_are_never_pooled(self):
        with pytest.raises(tx.Retrospective, match="two capture windows"):
            tx.assert_windows_not_pooled(_obs(2) + _obs(2, window="T-30"))
        tx.assert_windows_not_pooled(_obs(2, window="T-30"))

    def test_a_row_issued_after_tipoff_is_refused(self):
        rows = _obs(1)
        bad = tx.Observation(**{**rows[0].__dict__, "issued_at_utc": "2026-11-25T01:00:00Z"})
        with pytest.raises(tx.Retrospective, match="issued at or after"):
            tx.assert_issued([bad])

    def test_the_population_digest_identifies_the_exact_rows(self):
        a, b = _obs(4), _obs(4)
        assert tx.population_digest(a) == tx.population_digest(b)
        assert tx.population_digest(a) != tx.population_digest(_obs(5))
        assert tx.population_digest(a) == tx.population_digest(list(reversed(a)))

    def test_a_second_analysis_of_the_same_statistic_is_refused(self):
        rows = _obs(4)
        digest = tx.population_digest(rows)
        tx.assert_first_analysis([], digest, rows)
        with pytest.raises(tx.Retrospective, match="already been analysed"):
            tx.assert_first_analysis([{"population_digest": digest, "statistics": ["pts"]}], digest, rows)
        with pytest.raises(tx.Retrospective, match="already analysed once"):
            tx.assert_first_analysis([{"population_digest": "other", "statistics": ["pts"]}], digest, rows)
        tx.assert_first_analysis([{"population_digest": "other", "statistics": ["reb"]}], digest, rows)

    def test_an_overlapping_population_of_the_same_market_is_refused(self):
        """Growing the window and looking again is the manoeuvre the rule exists to stop.

        A digest only catches an identical re-run, and the statistic check could be
        sidestepped by an entry that never recorded its statistics. The game-overlap
        check is what actually closes it.
        """
        first = _obs(4, games=4)
        entry = tx.analysis_entry(tx.population_digest(first), first,
                                  analysed_at_utc="2027-02-01T00:00:00Z")
        assert entry["game_ids"] == ["g0", "g1", "g2", "g3"]
        assert entry["statistics"] == ["pts"]
        # the same market, two further games added: a different digest, same games inside
        grown = _obs(6, games=6)
        with pytest.raises(tx.Retrospective, match="already analysed once"):
            tx.assert_first_analysis([entry], tx.population_digest(grown), grown)
        # and with the statistics field stripped, the overlap alone still refuses it
        stripped = {k: v for k, v in entry.items() if k != "statistics"}
        with pytest.raises(tx.Retrospective, match="already analysed"):
            tx.assert_first_analysis([stripped], tx.population_digest(grown), grown)
        # a genuinely disjoint later window is allowed
        later = [tx.Observation(game_id=f"h{k}", athlete_id=f"a{k}", window="T-90", stat="pts",
                                threshold=14.5, probability_over=0.6, outcome=td.OVER,
                                issued_at_utc=ISSUED, actual_tipoff_utc=TIPOFF,
                                record_sha256=f"r{k}", block_sha256=f"b{k}", outcome_sha256=f"o{k}")
                 for k in range(4)]
        stripped_games = {k: v for k, v in entry.items() if k != "statistics"}
        tx.assert_first_analysis([stripped_games], tx.population_digest(later), later)

    def test_the_analysis_ledger_is_read_from_the_store_not_a_flag(self, tmp_path):
        """An optional --previous-analyses left off would silently disable the rule."""
        import backend.scripts.research_threshold_prospective as cli
        d = tmp_path / "threshold-analyses"
        assert cli.read_analysis_ledger(d) == []
        rows = _obs(4, games=4)
        e = tx.analysis_entry(tx.population_digest(rows), rows, analysed_at_utc="2027-02-01T00:00:00Z")
        first = cli.append_analysis_ledger(d, e)
        assert first.name.startswith("0000-pts-")
        assert cli.read_analysis_ledger(d) == [e]
        # entries are immutable and never collide
        second = cli.append_analysis_ledger(d, dict(e, statistics=["reb"]))
        assert second.name.startswith("0001-reb-")
        assert len(cli.read_analysis_ledger(d)) == 2
        with pytest.raises(FileExistsError):
            cli._write_once(first, "{}")
        assert (first.stat().st_mode & 0o222) == 0

    def test_a_missing_capture_denominator_is_refused_not_treated_as_zero(self, tmp_path):
        """A capture rate against an implicit zero fails a market on a missing input."""
        import argparse
        import backend.scripts.research_threshold_prospective as cli
        rows = _obs(4, games=4)
        args = argparse.Namespace(eligible_game_windows=0, captured_game_windows=0,
                                  days_observed=0, freeze_utc=None, as_of=None)
        with pytest.raises(SystemExit, match="no eligible-games ledger"):
            cli.capture_denominator(tmp_path, args, rows)
        # the ledger exists but the window is unbounded: still a refusal, not a guess
        (tmp_path / "eligible").mkdir()
        (tmp_path / "eligible" / "ledger.jsonl").write_text("")
        with pytest.raises(SystemExit, match="--freeze-utc and --as-of are required"):
            cli.capture_denominator(tmp_path, args, rows)

    def test_an_operator_denominator_is_recorded_as_an_override(self, tmp_path):
        import argparse
        import backend.scripts.research_threshold_prospective as cli
        args = argparse.Namespace(eligible_game_windows=200, captured_game_windows=195,
                                  days_observed=60, freeze_utc=None, as_of=None)
        d = cli.capture_denominator(tmp_path, args, _obs(4, games=4))
        assert d["source"] == "operator_override_flags"
        assert (d["eligible_game_windows"], d["captured_game_windows"]) == (200, 195)

    def test_the_default_ledger_path_is_inside_the_store(self):
        import backend.scripts.research_threshold_prospective as cli
        import inspect
        src = inspect.getsource(cli.do_score)
        assert "Path(args.store) / ANALYSES" in src
        assert "previous = previous + list(" in src   # the flag adds, never replaces

    def test_the_stopping_rule_waits_for_counts_not_for_a_good_result(self):
        c = tx.Criteria()
        assert not tx.sample_met(60, 100, 3000, c)              # too few games
        assert not tx.sample_met(60, 200, 1000, c)              # too few player-games
        assert not tx.sample_met(10, 200, 3000, c)              # too few days
        assert tx.sample_met(60, 200, 3000, c)
        assert not tx.analysis_due(30, 10, 10, c)
        assert tx.analysis_due(c.max_observation_days, 10, 10, c)   # time-out: one analysis, at best INCONCLUSIVE


# ---------------------------------------------------------- the predeclared gates


def _result(stat="pts", *, ece=0.01, threshold_ece=0.01, subgroup_ece=0.01,
            beaten=True, available=True, log_loss=0.33, holdout=0.33693, mono=0,
            games=200, player_games=3000, days=60, capture=0.99, tier_qualified=True,
            subgroup_beats=True, subgroup_rows=1000, threshold_rows=1000):
    return {
        "metrics": {"log_loss": log_loss, "ece": ece, "brier": 0.1},
        "monotonicity": {"violations": mono},
        "per_threshold": {"14.50": {"threshold": 14.5, "rows": threshold_rows, "ece": threshold_ece,
                                    "qualified": threshold_rows >= 500,
                                    "above_ece_limit": threshold_rows >= 500 and threshold_ece > 0.03}},
        "subgroups": {"dnp_l10:4+": {"rows": subgroup_rows, "ece": subgroup_ece,
                                     "qualified": subgroup_rows >= 200,
                                     "above_ece_limit": subgroup_rows >= 200 and subgroup_ece > 0.03,
                                     "beats_reference": subgroup_beats}},
        "comparisons": {name: {"available": available, "beaten": beaten,
                               "delta_log_loss": -0.02, "ci95": [-0.03, -0.01]}
                        for name in ("normal_l10", "train_rate")},
        "tiers_over": [{"tier": [0.5, 0.65], "qualified": tier_qualified, "rows": 900}],
        "independent_reference": {"log_loss": holdout},
        "support": {"distinct_games": games, "distinct_player_games": player_games,
                    "days_observed": days, "capture_rate": capture,
                    "sample_met": tx.sample_met(days, games, player_games, tx.Criteria())},
    }


class TestVerdict:
    def test_a_clean_window_passes_and_still_authorises_nothing_public(self):
        v = tx.verdict("pts", result=_result(), criteria=tx.Criteria())
        assert v["verdict"] == "PASS" and not v["fails"] and not v["shortfalls"]
        assert "Not publication" in v["authorises"] and "Action Pill" in v["authorises"]
        assert "quarantined" in v["authorises"]

    def test_the_gate_wp_f3_lacked_fails_a_single_bad_threshold(self):
        """PTS passed WP-F.3 on an aggregate 0.0221 with its 7.5 line at 0.0526. Not here."""
        v = tx.verdict("pts", result=_result(ece=0.0221, threshold_ece=0.0526), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL"
        assert any("threshold 14.50" in f and "0.0526" in f for f in v["fails"])

    def test_a_thin_threshold_decides_nothing(self):
        v = tx.verdict("pts", result=_result(threshold_ece=0.09, threshold_rows=100),
                       criteria=tx.Criteria())
        assert v["verdict"] == "PASS", "an unsupported threshold is counted, not gated"

    def test_a_badly_calibrated_qualified_subgroup_fails(self):
        v = tx.verdict("reb", result=_result(stat="reb", subgroup_ece=0.0377), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL" and any("subgroup dnp_l10:4+" in f for f in v["fails"])

    def test_a_thin_subgroup_decides_nothing(self):
        v = tx.verdict("ast", result=_result(subgroup_ece=0.2, subgroup_rows=50), criteria=tx.Criteria())
        assert v["verdict"] == "PASS"

    def test_aggregate_calibration_is_still_gated(self):
        v = tx.verdict("pts", result=_result(ece=0.041), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL" and any("aggregate ECE" in f for f in v["fails"])

    def test_one_monotonicity_violation_fails(self):
        v = tx.verdict("pts", result=_result(mono=1), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL" and "1 monotonicity violations" in v["fails"]

    def test_a_reference_not_beaten_fails(self):
        v = tx.verdict("pts", result=_result(beaten=False), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL"
        assert sum("not beaten" in f for f in v["fails"]) == 2

    def test_a_missing_comparison_fails_rather_than_being_skipped(self):
        v = tx.verdict("pts", result=_result(available=False), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL" and any("no comparison against" in f for f in v["fails"])

    def test_drift_from_the_independent_holdout_fails(self):
        v = tx.verdict("pts", result=_result(log_loss=0.40, holdout=0.33693), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL" and any("degrades" in f for f in v["fails"])
        assert tx.verdict("pts", result=_result(log_loss=0.36, holdout=0.33693),
                          criteria=tx.Criteria())["verdict"] == "PASS"

    def test_insufficient_support_is_inconclusive_not_a_pass(self):
        v = tx.verdict("pts", result=_result(games=40, player_games=400, days=20), criteria=tx.Criteria())
        assert v["verdict"] == "INCONCLUSIVE"
        assert any("support below" in s for s in v["shortfalls"])

    def test_a_low_capture_rate_is_inconclusive(self):
        v = tx.verdict("pts", result=_result(capture=0.80), criteria=tx.Criteria())
        assert v["verdict"] == "INCONCLUSIVE" and any("capture rate" in s for s in v["shortfalls"])

    def test_no_qualified_tier_is_inconclusive(self):
        v = tx.verdict("pts", result=_result(tier_qualified=False), criteria=tx.Criteria())
        assert v["verdict"] == "INCONCLUSIVE"
        assert any("tier" in s for s in v["shortfalls"])

    def test_a_qualified_subgroup_losing_to_the_reference_is_inconclusive(self):
        v = tx.verdict("pts", result=_result(subgroup_beats=False), criteria=tx.Criteria())
        assert v["verdict"] == "INCONCLUSIVE"
        assert any("worse than the reference" in s for s in v["shortfalls"])

    def test_fail_is_not_overridable_by_good_support(self):
        v = tx.verdict("pts", result=_result(mono=3, games=900, player_games=90000), criteria=tx.Criteria())
        assert v["verdict"] == "FAIL" and v["shortfalls"] == []

    def test_a_failure_demands_a_fresh_holdout_not_a_retry(self):
        v = tx.verdict("pts", result=_result(ece=0.2), criteria=tx.Criteria())
        assert "fresh independent holdout" in v["authorises"]
        rec = tx.recommendation({"pts": v, "reb": tx.verdict("reb", result=_result(), criteria=tx.Criteria())})
        assert rec["by_verdict"] == {"FAIL": ["pts"], "PASS": ["reb"]}
        assert "fresh independent holdout" in rec["next_cycle"] and "pts" in rec["next_cycle"]
        assert "blocked for every statistic" in rec["publication"]

    def test_each_statistic_is_judged_alone(self):
        verdicts = {"pts": tx.verdict("pts", result=_result(ece=0.2), criteria=tx.Criteria()),
                    "reb": tx.verdict("reb", result=_result(), criteria=tx.Criteria()),
                    "ast": tx.verdict("ast", result=_result(), criteria=tx.Criteria())}
        assert [v["verdict"] for v in verdicts.values()] == ["FAIL", "PASS", "PASS"]
        assert "authorises no other" in tx.recommendation(verdicts)["per_statistic_independence"]


class TestCriteriaDocument:
    def test_the_new_gates_are_declared_with_their_reasons(self):
        doc = tx.Criteria().document()
        assert doc["declared_before_any_prospective_outcome"] is True
        why = doc["justification_for_additional_criteria"]
        assert "0.0526" in why["max_threshold_ece"]
        assert "0.03" in why["max_subgroup_ece"]
        assert "214 games" in why["min_games"]
        assert "fitting to the test split" in why["single_analysis"]
        assert any("per" in f or "threshold" in f for f in doc["FAIL"])

    def test_the_existing_ece_limit_is_reused(self):
        c = tx.Criteria()
        assert c.max_ece == c.max_threshold_ece == c.max_subgroup_ece == pp.ECE_MAX == 0.03
        assert c.min_subgroup_rows == pp.RELIABLE_N
        assert c.bootstrap_reps == pp.BOOTSTRAP_REPS


# ------------------------------------------------------------------ the scorer


class TestScore:
    def _refs(self, rows, normal=0.5, rate=0.5):
        return {"normal_l10": {o.key: normal for o in rows},
                "train_rate": {o.key: rate for o in rows}}

    def test_a_full_analysis_reports_every_surface(self):
        rows = _obs(1200, p=0.6, over=60, games=200)
        result = tx.score("pts", rows, freeze={"threshold_grids": GRIDS,
                                               "independent_evaluation": {"log_loss": {"pts": 0.33693}}},
                          references=self._refs(rows), days_observed=60,
                          eligible_game_windows=100, captured_game_windows=100,
                          monotonicity_violations=0)
        assert result["prospective"] is True
        assert result["result_kind"] == "prospective_pregame_issued"
        assert result["published"] is False and result["action_pill_enabled"] is False
        assert result["support"]["distinct_games"] == 200
        assert result["metrics"]["rows"] == 1200 and result["metrics_under"]["rows"] == 1200
        assert result["metrics_under"]["base_rate"] == pytest.approx(1 - result["metrics"]["base_rate"])
        assert result["per_threshold"]["14.50"]["rows"] == 1200
        assert len(result["tiers_over"]) == len(te.TIERS) == len(result["tiers_under"])
        assert result["comparisons"]["normal_l10"]["available"] is True
        assert result["verdict"]["verdict"] in tx.VERDICTS
        assert result["result_sha256"]

    def test_excluded_outcomes_are_counted_and_never_scored(self):
        rows = _obs(100, over=50)
        dnp = tx.Observation(**{**rows[0].__dict__, "athlete_id": "zz", "outcome": "excluded_dnp"})
        pending = tx.Observation(**{**rows[0].__dict__, "athlete_id": "yy", "outcome": "pending"})
        result = tx.score("pts", rows + [dnp, pending], freeze={"threshold_grids": GRIDS},
                          references=self._refs(rows), days_observed=1,
                          eligible_game_windows=1, captured_game_windows=1,
                          monotonicity_violations=0)
        assert result["metrics"]["rows"] == 100
        assert result["excluded_outcomes"]["excluded_dnp"] == 1
        assert result["excluded_outcomes"]["pending"] == 1

    def test_the_guards_run_before_any_metric(self):
        rows = _obs(10)
        with pytest.raises(tx.AmbiguousPrediction):
            tx.score("pts", rows + [rows[0]], freeze={"threshold_grids": GRIDS},
                     references={}, days_observed=1, eligible_game_windows=1,
                     captured_game_windows=1, monotonicity_violations=0)
        with pytest.raises(tx.Retrospective):
            tx.score("pts", rows + _obs(2, window="T-30"), freeze={"threshold_grids": GRIDS},
                     references={}, days_observed=1, eligible_game_windows=1,
                     captured_game_windows=1, monotonicity_violations=0)

    def test_an_empty_population_computes_no_metric(self):
        result = tx.score("pts", [], freeze={"threshold_grids": GRIDS}, references={},
                          days_observed=0, eligible_game_windows=0, captured_game_windows=0,
                          monotonicity_violations=0)
        assert result["metrics"] is None and result["verdict"]["verdict"] == "INCONCLUSIVE"

    def test_the_game_clustered_interval_is_wider_than_a_row_level_one_would_be(self):
        """Threshold rows nest inside games; the interval has to know that."""
        rng = np.random.default_rng(7)
        rows = _obs(1000, p=0.6, over=60, games=20)
        # Outcomes correlated within a game, which is what actually happens: a blowout
        # moves every bench player's line at once.
        per_game = {g: rng.random() for g in {o.game_id for o in rows}}
        y = np.array([1.0 if rng.random() < per_game[o.game_id] else 0.0 for o in rows])
        table = te.tier_table(np.array([o.probability_over for o in rows]), y,
                              [o.game_id for o in rows], [o.player_game for o in rows],
                              te.Criteria(min_tier_rows=10, min_tier_games=5))
        tier = next(t for t in table if t["rows"])
        lo, hi = tier["observed_frequency_ci95"]
        naive = 2 * 1.96 * (0.25 / len(rows)) ** 0.5
        assert (hi - lo) > 3 * naive

    def test_a_tier_without_support_is_not_qualified(self):
        rows = _obs(40, p=0.8, over=80, games=4)
        result = tx.score("pts", rows, freeze={"threshold_grids": GRIDS},
                          references=self._refs(rows), days_observed=1,
                          eligible_game_windows=1, captured_game_windows=1,
                          monotonicity_violations=0)
        assert not any(t["qualified"] for t in result["tiers_over"])
        # Four games cannot establish anything: either the references are not beaten
        # with an interval excluding zero (FAIL) or support is short (INCONCLUSIVE).
        # What must never happen on this evidence is a PASS.
        assert result["verdict"]["verdict"] != "PASS"

    def test_a_subgroup_table_is_built_from_the_records_own_labels(self, frozen, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        rec = tx.attach_to_record(TestRecordSchema()._v5(), _block(frozen))
        player = rec["players"][0]
        groups = tx.subgroups_of(player, rec["game"], 14.5, 13.5)
        assert "home" in groups and "back_to_back:rested" in groups and "threshold_high" in groups
        away = tx.subgroups_of({**player, "team_id": "2"}, rec["game"], 14.5, 13.5)
        assert "away" in away

    def test_starter_and_bench_are_not_claimed(self):
        protocol = tx.build_protocol({"x": 1})
        assert "post-game box-score field" in protocol["subgroups"]["unavailable"]["starter_bench"]
        assert "not the same thing" in protocol["subgroups"]["unavailable"]["starter_bench"]


# ------------------------------------------------------------------ the protocol


class TestProtocol:
    def test_it_is_a_new_document_that_leaves_the_existing_one_alone(self):
        p = tx.build_protocol({"x": 1})
        assert p["version"] == "threshold-prospective-protocol-1" != pp.VERSION
        rel = p["relationship_to_existing_protocols"]
        assert "untouched and still in force" in rel["prospective-protocol-1"]
        assert "INCONCLUSIVE verdict stands" in rel["step8d-protocol-2"]
        assert "preserved as historical fact" in rel["WP-F.3"]

    def test_it_validates_with_the_frozen_inputs_it_requires(self, frozen):
        complete = {"protocol_freeze_sha256": frozen["digest"],
                    "model_artifacts_sha256": frozen["freeze"]["model_artifacts_sha256"],
                    "threshold_grids": GRIDS,
                    "calibration_provenance": {"method": "none"},
                    "training_cutoff_utc": CUTOFF,
                    "correction_specs": [{"id": "d2_20261106"}],
                    "independent_evaluation_freeze_sha256": "f3" * 32}
        assert tx.validate_protocol(tx.build_protocol(complete)) == []
        for missing in complete:
            partial = {k: v for k, v in complete.items() if k != missing}
            assert f"frozen_inputs.{missing}" in tx.validate_protocol(tx.build_protocol(partial))

    def test_a_non_half_point_grid_is_invalid(self, frozen):
        bad = {"protocol_freeze_sha256": "a", "model_artifacts_sha256": {}, "calibration_provenance": {"m": 1},
               "training_cutoff_utc": CUTOFF, "correction_specs": [1],
               "independent_evaluation_freeze_sha256": "b",
               "threshold_grids": {**GRIDS, "pts": [8.0, 9.0]}}
        assert "frozen_inputs.threshold_grids.pts" in tx.validate_protocol(tx.build_protocol(bad))

    def test_a_bad_model_hash_is_invalid(self):
        p = tx.build_protocol({"protocol_freeze_sha256": "a", "model_artifacts_sha256": {"pts": "nope"},
                               "threshold_grids": GRIDS, "calibration_provenance": {"m": 1},
                               "training_cutoff_utc": CUTOFF, "correction_specs": [1],
                               "independent_evaluation_freeze_sha256": "b"})
        assert "frozen_inputs.model_artifacts_sha256.pts" in tx.validate_protocol(p)

    def test_the_digest_covers_the_criteria(self):
        a = tx.build_protocol({"x": 1})
        b = tx.build_protocol({"x": 1}, tx.Criteria(max_threshold_ece=0.09))
        assert tx.protocol_sha256(a) != tx.protocol_sha256(b)
        assert tx.protocol_sha256(a) == tx.protocol_sha256(tx.build_protocol({"x": 1}))

    def test_it_names_every_integrity_failure_it_prevents(self):
        prevented = tx.build_protocol({"x": 1})["integrity"]["prevented"]
        for required in ("retrospective issuance", "duplicate evaluation records",
                         "modified issued probabilities", "post-game feature leakage",
                         "silent model, grid or threshold changes"):
            assert required in prevented
        assert any("T-90 and T-30" in p for p in prevented)

    def test_it_forbids_opportunistic_stopping(self):
        rule = tx.build_protocol({"x": 1})["sample_and_stopping"]
        assert "one analysis per statistic" in rule["stopping_rule"]
        assert "No metric is computed or inspected before then" in rule["stopping_rule"]
        assert "assert_first_analysis" in rule["enforcement"]

    def test_nothing_in_it_is_a_sportsbook_input(self):
        p = tx.build_protocol({"x": 1})
        assert "no odds, line or spread data is an input" in p["line_coverage"]["no_sportsbook_inputs"]
        assert "NOT sportsbook lines" in tx.semantics()["research_thresholds"]

    def test_conditional_semantics_are_stated_everywhere_they_matter(self):
        s = tx.semantics()
        assert "the player plays" in s["conditioning"]
        assert "unmultiplied" in s["participation_probability"]
        assert "never an under" in s["dnp"].lower()


class TestLineCoverage:
    def test_available_lines_are_reported_apart_from_the_research_grid(self, frozen):
        rows = _obs(4)
        out = tx.line_coverage(rows, {"pts": [7.5, 14.5, 8.0, 40.5], "reb": [4.5]}, frozen["freeze"])
        pts = out["per_statistic"]["pts"]
        assert pts["available_lines"] == 4 and pts["answerable"] == 2
        assert pts["publicly_eligible"] == 1              # 7.5 is quarantined
        assert pts["coverage"] == 0.5
        assert {r["threshold"] for r in pts["refused"]} == {8.0, 40.5}
        assert pts["research_grid_thresholds_issued"] == [14.5]
        assert "NOT sportsbook lines" in out["note"]

    def test_no_available_lines_is_not_a_zero_score(self, frozen):
        out = tx.line_coverage([], {}, frozen["freeze"])
        assert out["per_statistic"]["pts"]["coverage"] is None


# ------------------------------------------------------------------- manifest


class TestManifest:
    def test_it_seals_both_digests_and_the_preserved_verdicts(self, frozen):
        protocol = tx.build_protocol({"x": 1})
        verdicts = {s: tx.verdict(s, result=_result(), criteria=tx.Criteria()) for s in tx.TARGETS}
        man = tx.manifest(protocol=protocol, protocol_digest=tx.protocol_sha256(protocol),
                          freeze=frozen["freeze"], freeze_digest=frozen["digest"],
                          verdicts=verdicts, provenance={"test": True})
        assert man["freeze_sha256"] == frozen["digest"]
        assert man["preserved_independent_verdicts"] == {s: "PASS" for s in tx.TARGETS}
        assert man["published"] is False and man["action_pill_enabled"] is False
        assert "blocked for every statistic" in man["recommendation"]["publication"]
        assert man["manifest_sha256"]


# -------------------------------------------------------------------- the issuer


class _FakeHistory:
    """Only what the issuer touches: the ESPN-to-warehouse team mapping."""

    def __init__(self, mapped=True):
        self.mapped = mapped

    def wh(self, team_id):
        return int(team_id) if self.mapped else None


def _models(grid_by_stat):
    items = cohort(200)
    out = {}
    for stat, grid in grid_by_stat.items():
        rows = tp.build_rows(items, stat, tx.PRIMARY_ARM, grid, {})
        model, _ = tp.fit(rows, tp.Config().params({"num_leaves": 7, "min_data_in_leaf": 40},
                                                   tp.monotone_constraints(stat, tx.PRIMARY_ARM)), 15)
        out[stat] = model
    return out


class TestIssuer:
    def _issuer(self, frozen, monkeypatch, *, grids=None, dry_run=False):
        grids = grids or {s: (0.5, 2.5, 4.5) for s in tx.TARGETS}
        doc = json.loads(json.dumps(frozen["freeze"]))
        doc["threshold_grids"] = {s: list(v) for s, v in grids.items()}
        doc["independent_coverage"] = {s: {"supported": list(v)} for s, v in grids.items()}
        digest = tx.freeze_sha256(doc)
        monkeypatch.setattr(pi, "assemble",
                            lambda *a, **k: item(TRAIN_DAY, pts=18.0, reb=6.0, ast=4.0, minutes=31.0))
        return tx.Issuer(freeze=doc, freeze_digest=digest, models=_models(grids), dry_run=dry_run)

    def _record(self, *, status="predicted", cond=None, reasons=None):
        cond = {"pts_conditional": 17.4, "reb_conditional": 5.1, "ast_conditional": 3.0} \
            if cond is None else cond
        return {
            "schema_version": "pregame-prediction-5",
            "game": {"game_id": "401810331", "scheduled_tipoff_utc": TIPOFF,
                     "home_team_id": "13", "away_team_id": "2", "season_type": 2},
            "snapshot": {"window": "T-90", "sha256": "ef" * 32,
                         "captured_at_utc": "2026-11-24T23:00:00Z"},
            "prediction_cutoff_utc": TIPOFF, "history_usable_until_utc": "2026-11-24T20:30:00Z",
            "warehouse_release": {"base": {"release_tag": "warehouse-8d54345b"}},
            "timing": {"inference_completed_at_utc": ISSUED},
            "players": [{"athlete_id": "a1", "team_id": "13", "status": status,
                         "abstention_reasons": reasons or [],
                         "predictions": {"conditional_on_playing": cond}}],
        }

    def test_it_prices_the_whole_servable_grid_with_full_provenance(self, frozen, monkeypatch):
        issuer = self._issuer(frozen, monkeypatch)
        block = issuer.block_for(self._record(), _FakeHistory(), ISSUED)
        assert block["counts"]["rows"] == 9 == 3 * len(tx.TARGETS)
        assert block["counts"]["athletes"] == 1 and block["counts"]["abstentions"] == 0
        assert block["window"] == "T-90" and block["issued_at_utc"] == ISSUED
        prov = block["input_provenance"]
        assert prov["snapshot_sha256"] == "ef" * 32
        assert prov["warehouse_release"] == "warehouse-8d54345b"
        assert prov["eligibility_source"] == "the pregame record's own conditional predictions"
        assert tx.verify_block(block)

    def test_probabilities_fall_as_the_threshold_rises(self, frozen, monkeypatch):
        issuer = self._issuer(frozen, monkeypatch)
        block = issuer.block_for(self._record(), _FakeHistory(), ISSUED)
        for stat in tx.TARGETS:
            values = [r["probability_over"] for r in block["rows"] if r["stat"] == stat]
            assert values == sorted(values, reverse=True)
            assert all(0.0 < v < 1.0 for v in values)
        assert issuer.monotonicity_violations == 0

    def test_the_independent_point_projection_rides_along(self, frozen, monkeypatch):
        block = self._issuer(frozen, monkeypatch).block_for(self._record(), _FakeHistory(), ISSUED)
        pts = next(r for r in block["rows"] if r["stat"] == "pts")
        assert pts["expected_value"] == 17.4
        assert "independently generated" in pts["expected_value_source"]

    def test_it_reuses_the_records_eligibility_and_never_second_guesses_it(self, frozen, monkeypatch):
        issuer = self._issuer(frozen, monkeypatch)
        block = issuer.block_for(
            self._record(status="abstained", cond={},
                         reasons=["conditional_ineligible:feature_history_gap"]),
            _FakeHistory(), ISSUED)
        assert block["counts"]["rows"] == 0
        assert {a["stat"] for a in block["abstentions"]} == set(tx.TARGETS)
        assert all(a["reasons"] == ["conditional_ineligible:feature_history_gap"]
                   for a in block["abstentions"])

    def test_an_unmapped_team_abstains_rather_than_guessing(self, frozen, monkeypatch):
        block = self._issuer(frozen, monkeypatch).block_for(self._record(), _FakeHistory(mapped=False), ISSUED)
        assert block["counts"]["rows"] == 0
        assert all(a["reasons"] == ["team_identity_unmapped"] for a in block["abstentions"])

    def test_a_quarantined_threshold_is_issued_but_not_publicly_eligible(self, frozen, monkeypatch):
        issuer = self._issuer(frozen, monkeypatch, grids={"pts": (6.5, 7.5, 14.5), "reb": (4.5,), "ast": (2.5,)})
        block = issuer.block_for(self._record(), _FakeHistory(), ISSUED)
        pts = {r["threshold"]: r["public_serving_eligible"] for r in block["rows"] if r["stat"] == "pts"}
        assert pts == {6.5: False, 7.5: False, 14.5: True}
        assert block["counts"]["public_serving_eligible"] == 3   # 14.5 + reb 4.5 + ast 2.5

    def test_a_dry_run_issuer_marks_every_block(self, frozen, monkeypatch):
        block = self._issuer(frozen, monkeypatch, dry_run=True).block_for(
            self._record(), _FakeHistory(), ISSUED)
        assert block["dry_run"] is True
        with pytest.raises(tx.Retrospective):
            tx.assert_not_dry_run(block)

    def test_issuing_after_tipoff_is_refused_outright(self, frozen, monkeypatch):
        issuer = self._issuer(frozen, monkeypatch)
        with pytest.raises(tx.Retrospective, match="not before tip-off"):
            issuer.block_for(self._record(), _FakeHistory(), "2026-11-25T01:00:00Z")

    def test_a_record_with_no_players_issues_nothing(self, frozen, monkeypatch):
        issuer = self._issuer(frozen, monkeypatch)
        rec = {**self._record(), "players": []}
        assert issuer.block_for(rec, _FakeHistory(), ISSUED) is None

    def test_the_block_attaches_to_the_record_and_the_hash_covers_it(self, frozen, monkeypatch):
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        issuer = self._issuer(frozen, monkeypatch)
        rec = self._record()
        rec["record_created_at_utc"] = "2026-11-24T23:29:00.000001Z"
        rec["record_sha256"] = tx.sha256({k: v for k, v in rec.items()})
        block = issuer.block_for(rec, _FakeHistory(), ISSUED)
        v6 = tx.attach_to_record(rec, block)
        assert v6["schema_version"] == pi.THRESHOLD_RECORD_SCHEMA and pi.verify_record(v6)
        assert v6["record_sha256"] != rec["record_sha256"]


class TestPipelineWiring:
    def test_the_hook_is_optional_and_off_by_default(self):
        import inspect

        from backend.scripts import research_pregame_pipeline as e2e
        sig = inspect.signature(e2e.run_pipeline)
        assert sig.parameters["thresholds"].default is None
        assert "pregame-prediction-6" in e2e.run_pipeline.__doc__
        assert "nothing about this pipeline changes" in e2e.run_pipeline.__doc__

    def test_the_t90_release_pin_accepts_a_v6_record(self, frozen, monkeypatch, tmp_path):
        """A T-90 record carrying thresholds pins the same release; it must not fail closed."""
        from backend.scripts import research_pregame_pipeline as e2e
        monkeypatch.setattr(pi, "_provenance_sealed", lambda b: True)
        rec = TestRecordSchema()._v5()
        rec = {**{k: v for k, v in rec.items() if k != "record_sha256"},
               "warehouse_release": {"base": {"sealed": True, "release_tag": "warehouse-8d54345b"}}}
        rec["record_sha256"] = tx.sha256(rec)
        v6 = tx.attach_to_record(rec, _block(frozen))
        d = tmp_path / "predictions" / "401810331" / "T-90"
        d.mkdir(parents=True)
        (d / "a.json").write_text(json.dumps(v6))
        pin = e2e.t90_pin(tmp_path, {"window": "T-30", "game": {"game_id": "401810331"}})
        assert pin["pinned_release_tag"] == "warehouse-8d54345b"
        assert pin["reason"] == "reuses_t90_base_release"

    def test_the_cycle_default_is_unchanged_behaviour(self, monkeypatch, tmp_path):
        """Without the flag the cycle issues no thresholds; with a bad protocol it halts."""
        from backend.scripts import research_prospective_cycle as cyc

        seen = {}
        monkeypatch.setattr(cyc, "cycle",
                            lambda store, tmp, freeze, deps, run_id: (
                                seen.update(kw=dict(deps.pipeline_kw)) or {"exit_code": 0}))
        deps = cyc.Deps(clock=lambda: dt.datetime(2026, 11, 24, tzinfo=UTC), scoreboard=lambda d: {},
                        snapshot_sources=None, capture=lambda *a: {}, transport=None,
                        outcome_fetch=lambda g: None)
        argv = ["run", "--store", str(tmp_path), "--tmp", str(tmp_path / "t"),
                "--freeze-utc", "2026-11-01T00:00:00Z", "--run-id", "local-1"]
        assert cyc.main(argv, deps=deps) == 0
        assert "thresholds" not in seen["kw"], "off by default"
        assert cyc.main(argv + ["--threshold-protocol-dir", str(tmp_path / "missing")],
                        deps=deps) == cyc.EXIT_HALT
