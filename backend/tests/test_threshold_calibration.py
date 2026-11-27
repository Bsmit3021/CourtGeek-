"""WP-F.2B.2: calibration reproducibility, monotonicity, timestamps, identity, leakage.

Every test here exercises a guarantee the calibrated model would otherwise
only claim. The pair that matters most is the monotonicity pair: a
non-decreasing map preserves the threshold ordering, and a falling one is
refused rather than applied, because a calibrated probability that rises with
the line is a contradiction a reader cannot see.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from backend.tests.research_env import require_lightgbm

require_lightgbm()

from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.services.research import threshold_calibration as tc  # noqa: E402
from backend.services.research import threshold_dataset as td  # noqa: E402
from backend.services.research import threshold_probability as tp  # noqa: E402
from backend.tests.test_threshold_probability import item  # noqa: E402

UTC = dt.timezone.utc
STAT = "pts"
ARM = "no_minutes_all_train"
GRID = (4.5, 9.5, 14.5, 19.5, 24.5)
#: Spread across months, because the out-of-fold scheme folds by calendar
#: month and a single-day cohort would produce exactly one fold.
FIRST_DAY = dt.datetime(2025, 7, 2, 0, 30, tzinfo=UTC)


def spread(n: int):
    """`n` player-games spread over six months of the training split."""
    return [item(FIRST_DAY + dt.timedelta(days=(k % 170)),
                 pts=float(4 + (k % 30)), reb=float(1 + k % 12), ast=float(k % 9),
                 minutes=float(12 + k % 24), game=f"g{k // 8}", athlete=f"a{k}")
            for k in range(n)]


# ------------------------------------------------------------------ the map's shape


@pytest.mark.parametrize("method", tc.METHODS)
def test_every_offered_method_is_a_non_decreasing_map(method):
    rng = np.random.default_rng(7)
    p = rng.random(3000)
    y = (rng.random(3000) < p).astype(float)
    calibrator = tc.fit_map(method, p, y, tc.Config())
    # The whole monotonicity argument for the calibrated model rests on this.
    assert tc.probe_max_decrease(calibrator) == 0.0
    assert tc.monotone(STAT, calibrator).method == method


def test_a_falling_map_is_refused_rather_than_applied():
    falling = pp.Calibrator("platt", {"a": -1.0, "b": 0.0})
    with pytest.raises(tc.CalibrationError, match="falls by"):
        tc.assert_non_decreasing(falling)


def test_a_hand_edited_isotonic_table_that_dips_is_refused():
    # PAV cannot produce this, but a stored artifact could be edited; the
    # guard measures the map rather than trusting where it came from.
    dipping = pp.Calibrator("isotonic", {"x": [0.0, 0.4, 0.5, 1.0], "y": [0.1, 0.8, 0.2, 0.9]})
    with pytest.raises(tc.CalibrationError):
        tc.assert_non_decreasing(dipping)


def test_a_non_decreasing_map_preserves_the_threshold_ordering_exactly():
    rng = np.random.default_rng(11)
    p = rng.random(2000)
    y = (rng.random(2000) < p).astype(float)
    mapped = tc.monotone(STAT, tc.fit_map("isotonic", p, y, tc.Config()))
    # A falling raw curve, as WP-F.2B.1 guarantees across a grid.
    curve = np.array([0.91, 0.72, 0.5, 0.31, 0.04])
    assert np.all(np.diff(mapped.apply(curve)) <= 0.0)


# --------------------------------------------------------- the per-threshold alternative


def test_independent_per_threshold_maps_are_shown_to_contradict_each_other():
    """The reason there is one map per statistic, measured rather than argued."""
    rng = np.random.default_rng(3)
    n_items, thresholds = 300, np.array(GRID)
    item_keys, ts, raw, y = [], [], [], []
    for i in range(n_items):
        level = rng.normal(14, 6)
        for t in thresholds:
            item_keys.append(f"g{i}:a{i}")
            ts.append(t)
            # A falling-in-threshold raw probability, plus per-threshold noise
            # that independent maps will happily amplify.
            raw.append(float(np.clip(1 / (1 + np.exp((t - level) / 3)) + rng.normal(0, 0.02), 1e-3, 1 - 1e-3)))
            y.append(float(level + rng.normal(0, 4) > t))
    rows = tp.Rows(stat=STAT, arm=ARM, names=("threshold",),
                   X=np.zeros((len(y), 0)), y=np.array(y), thresholds=np.array(ts),
                   item_keys=tuple(item_keys), game_ids=tuple(k.split(":")[0] for k in item_keys),
                   starts=tuple())
    report = tc.per_threshold_crossings(rows, np.array(raw), tc.Config())
    assert report["comparable_steps"] > 0
    assert report["crossings"] > 0, "independent per-threshold maps must be shown to cross"
    assert "rejected" in report["verdict"]


# -------------------------------------------------------------------- reproducibility


def test_the_same_data_gives_a_bit_identical_map():
    rng = np.random.default_rng(5)
    p, y = rng.random(1500), (rng.random(1500) < 0.5).astype(float)
    a = tc.fit_map("platt", p, y, tc.Config())
    b = tc.fit_map("platt", p, y, tc.Config())
    assert a.params == b.params
    assert tc.monotone(STAT, a).to_json() == tc.monotone(STAT, b).to_json()


def test_the_calibrator_id_changes_with_the_map_and_with_the_protocol():
    rng = np.random.default_rng(6)
    p, y = rng.random(800), (rng.random(800) < 0.4).astype(float)
    one = tc.monotone(STAT, tc.fit_map("platt", p, y, tc.Config()))
    two = tc.monotone(STAT, tc.fit_map("isotonic", p, y, tc.Config()))
    digest = tc.protocol_sha256(tc.build_protocol())
    assert tc.calibrator_id(STAT, one, digest) == tc.calibrator_id(STAT, one, digest)
    assert tc.calibrator_id(STAT, one, digest) != tc.calibrator_id(STAT, two, digest)
    assert tc.calibrator_id(STAT, one, digest) != tc.calibrator_id(STAT, one, "other")


def test_the_protocol_document_has_a_stable_digest_and_says_what_it_is():
    protocol = tc.build_protocol()
    assert tc.protocol_sha256(protocol) == tc.protocol_sha256(tc.build_protocol())
    assert protocol["protocols"]["oof_train"]["independent"] is False
    assert protocol["protocols"]["val_early_late"]["independent"] is False
    assert protocol["test_split"]["used_for"] == []


# ------------------------------------------------------------------------- leakage


def test_a_test_split_player_game_cannot_reach_calibration():
    config = tc.Config()
    _, validation_end = config.baseline.boundaries
    late = item(validation_end + dt.timedelta(days=30), game="gT", athlete="aT")
    with pytest.raises(pf.LeakageError, match="test split"):
        tc.forbid_test_items([late], config)


def test_a_validation_player_game_cannot_enter_the_out_of_fold_fit():
    config = tc.Config()
    train_end, _ = config.baseline.boundaries
    inside = item(train_end + dt.timedelta(days=5), game="gV", athlete="aV")
    with pytest.raises(pf.LeakageError, match="training player-games only"):
        tc.out_of_fold([inside], STAT, ARM, GRID, {}, {}, 10, config)


def test_one_fold_per_player_game_is_measured_from_the_assignment():
    # One fold per player-game is the healthy case.
    tc.assert_one_fold_per_player_game({"g1:a1": "2025-01-01", "g2:a2": "2025-02-01"})


def test_a_player_game_scored_in_two_folds_is_refused():
    """Two folds for one player-game means a model scored rows it had seen."""
    with pytest.raises(pf.LeakageError, match="spans folds"):
        tc.assert_one_fold_per_player_game(_TwoFolds("g1:a1", "2025-01-01", "2025-02-01"))


class _TwoFolds(dict):
    """A fold assignment that really does give one key two folds.

    A plain dict cannot hold it, so the guard is fed the same iteration it
    would see while a second fold overwrote the first.
    """

    def __init__(self, key, first, second):
        super().__init__()
        self._pairs = ((key, first), (key, second))

    def items(self):
        return iter(self._pairs)


def test_the_calibration_fit_and_its_measurement_share_no_player_game():
    with pytest.raises(pf.LeakageError, match="both the calibration fit"):
        tc.assert_disjoint_player_games(["g1:a1", "g2:a2"], ["g2:a2"])
    tc.assert_disjoint_player_games(["g1:a1"], ["g2:a2"])


def test_the_secondary_split_leaves_the_embargo_between_its_halves():
    config = tc.Config()
    train_end, _ = config.baseline.boundaries
    items = [item(train_end + dt.timedelta(days=d), game=f"g{d}", athlete=f"a{d}")
             for d in range(2, 60, 2)]
    halves = tc.split_by_time(items, config)
    assert halves["fit"] and halves["measure"]
    latest_fit = max(i.sample.start for i in halves["fit"])
    earliest_measure = min(i.sample.start for i in halves["measure"])
    assert earliest_measure - latest_fit >= config.embargo
    tc.assert_disjoint_player_games([i.key for i in halves["fit"]],
                                    [i.key for i in halves["measure"]])


# -------------------------------------------------- monotonicity on a real fitted model


def _fitted(stat=STAT, arm=ARM, n=320):
    items = spread(n)
    grid = GRID
    config = tp.Config()
    rows = tp.build_rows(items, stat, arm, grid, {})
    params = config.params({"num_leaves": 15, "min_data_in_leaf": 40},
                           tp.monotone_constraints(stat, arm))
    model, _ = tp.fit(rows, params, 60)
    return items, grid, rows, model


def test_the_calibrated_composite_is_audited_on_the_real_grids():
    items, grid, rows, model = _fitted()
    raw = model.predict(rows)
    calibrator = tc.monotone(STAT, tc.fit_map("isotonic", raw, rows.y, tc.Config()))
    after = tc.monotonicity_after(model, calibrator, items, STAT, grid, {})
    assert after["steps"] == len(items) * (len(grid) - 1)
    assert after["violations"] == 0
    assert after["monotone"] is True
    assert after["calibrated"] is True


def test_the_audit_reports_violations_rather_than_hiding_them():
    items, grid, rows, model = _fitted()
    raw = model.predict(rows)
    calibrator = tc.monotone(STAT, tc.fit_map("none", raw, rows.y, tc.Config()))
    # A negative tolerance makes any flat step count, so the audit must speak.
    loud = tc.monotonicity_after(model, calibrator, items, STAT, grid, {}, tolerance=-1.0)
    assert loud["violations"] == loud["steps"] > 0
    assert loud["monotone"] is False


def test_calibration_does_not_create_a_crossing_the_raw_model_did_not_have():
    items, grid, rows, model = _fitted()
    raw = model.predict(rows)
    before = tp.monotonicity_audit(model, items, STAT, grid, {})
    for method in tc.METHODS:
        calibrator = tc.monotone(STAT, tc.fit_map(method, raw, rows.y, tc.Config()))
        after = tc.monotonicity_after(model, calibrator, items, STAT, grid, {})
        assert after["violations"] <= before["violations"] == 0, method


# --------------------------------------------------------- out-of-fold on real items


def test_out_of_fold_folds_are_fitted_only_on_earlier_rows():
    items = spread(900)
    config = tc.Config()
    pconfig = tp.Config()
    params = pconfig.params({"num_leaves": 15, "min_data_in_leaf": 40},
                            tp.monotone_constraints(STAT, ARM))
    oof = tc.out_of_fold(items, STAT, ARM, GRID, {}, params, 30, config)
    assert oof.fold_report, "expected at least one scored month"
    for fold in oof.fold_report:
        # Every fit row ends strictly before the fold it scores.
        assert dt.datetime.fromisoformat(fold["fit_last_start"]) < dt.datetime.fromisoformat(fold["fold"])
    assert len(oof) == oof.player_games * len(GRID)
    assert set(np.unique(oof.y).tolist()) <= {0.0, 1.0}


def test_the_method_is_chosen_without_reading_a_validation_row():
    items = spread(900)
    config = tc.Config()
    pconfig = tp.Config()
    params = pconfig.params({"num_leaves": 15, "min_data_in_leaf": 40},
                            tp.monotone_constraints(STAT, ARM))
    oof = tc.out_of_fold(items, STAT, ARM, GRID, {}, params, 30, config)
    starts = {i.key: i.sample.start for i in items}
    selection = tc.choose_method(oof, starts, config)
    assert selection["reads_validation"] is False
    assert selection["chosen"] in tc.METHODS
    train_end, _ = config.baseline.boundaries
    assert all(starts[k] < train_end for k in oof.item_keys)


# ------------------------------------------------------------------ threshold identity


@pytest.mark.parametrize("value,expected", [(27.5, "27.50"), (8.5, "8.50"), (0.5, "0.50"),
                                            (27.50, "27.50"), (105.5, "105.50")])
def test_a_threshold_key_is_exact_and_canonical(value, expected):
    assert tc.threshold_key(value) == expected


def test_two_different_thresholds_never_share_a_key():
    keys = {tc.threshold_key(t) for t in (0.5, 1.5, 8.5, 9.5, 27.5, 28.5)}
    assert len(keys) == 6


def test_a_threshold_finer_than_a_cent_is_refused_rather_than_rounded():
    with pytest.raises(ValueError, match="finer than a cent"):
        tc.threshold_key(27.5001)


# ------------------------------------------------------------------ prediction contract


def prediction(**over):
    base = dict(athlete_id="a1", game_id="g1", stat="pts", threshold=27.5,
                probability_over=0.42, model_id="m", model_version=tp.VERSION,
                calibrator_id="c", calibration_method="isotonic",
                training_cutoff_utc="2026-01-01T12:00:00+00:00",
                issued_at_utc="2026-01-02T12:00:00+00:00",
                calibration_provenance={"protocol_sha256": "x"})
    base.update(over)
    return tc.CalibratedPrediction(**base)


def test_a_record_is_identified_by_its_exact_threshold_not_by_its_model():
    one = prediction()
    assert one.identity == ("a1", "g1", "pts", "27.50")
    assert prediction(threshold=27.50).identity == one.identity
    assert prediction(threshold=28.5).identity != one.identity
    # The model is not part of the question it answers.
    assert prediction(model_id="other").identity == one.identity


def test_two_models_answering_one_question_raise_rather_than_one_winning():
    with pytest.raises(tc.AmbiguousPrediction, match="declare a precedence"):
        tc.select_unique([prediction(model_id="m1"), prediction(model_id="m2")])


def test_two_providers_answering_one_question_raise():
    with pytest.raises(tc.AmbiguousPrediction):
        tc.select_unique([prediction(provider="p1"), prediction(provider="p2")])


def test_two_calibrators_answering_one_question_raise():
    with pytest.raises(tc.AmbiguousPrediction):
        tc.select_unique([prediction(calibrator_id="c1"), prediction(calibrator_id="c2")])


def test_different_thresholds_from_one_origin_coexist():
    chosen = tc.select_unique([prediction(threshold=27.5), prediction(threshold=28.5)])
    assert len(chosen) == 2


def test_one_origin_with_two_different_probabilities_for_one_question_raises():
    with pytest.raises(tc.AmbiguousPrediction, match="two different records"):
        tc.select_unique([prediction(probability_over=0.4), prediction(probability_over=0.6)])


@pytest.mark.parametrize("p", [0.0, 1.0, -0.1, 1.5, float("nan"), float("inf")])
def test_a_probability_outside_the_open_unit_interval_is_refused(p):
    with pytest.raises(ValueError, match="strictly inside"):
        tc.assert_bounded(prediction(probability_over=p))


def test_timestamps_must_be_ordered_cutoff_then_issuance_then_tipoff():
    tc.assert_timestamps(prediction(), "2026-01-03T00:00:00+00:00")
    with pytest.raises(ValueError, match="at or after tip-off"):
        tc.assert_timestamps(prediction(), "2026-01-02T12:00:00+00:00")
    with pytest.raises(ValueError, match="not before issuance"):
        tc.assert_timestamps(prediction(training_cutoff_utc="2026-01-03T12:00:00+00:00"),
                             "2026-01-04T00:00:00+00:00")


@pytest.mark.parametrize("value", ["", None, "2026-01-02T12:00:00", "not a time", "2026"])
def test_a_timestamp_without_an_explicit_zone_is_refused(value):
    with pytest.raises(ValueError):
        tc.assert_timestamps(prediction(issued_at_utc=value), "2026-01-03T00:00:00+00:00")


def test_the_expected_value_is_optional_and_never_derived_from_the_probability():
    assert prediction().expected_value is None
    assert prediction().expected_value_source is None
    carried = prediction(expected_value=24.1, expected_value_source="step8c2")
    assert carried.expected_value == 24.1
    with pytest.raises(ValueError, match="not finite"):
        tc.assert_bounded(prediction(expected_value=float("nan")))


# --------------------------------------------------------------------------- honesty


def test_no_record_carries_a_validated_flag_and_none_is_releasable():
    one = prediction()
    assert not hasattr(one, "validated")
    body = one.to_json()
    assert "validated" not in body
    assert body["releasable"] is False
    assert body["independently_evaluated"] is False
    assert "no_independent_evaluation" in body["release_blockers"]
    assert "research_only" in body["release_blockers"]
    assert body["label"] == "RESEARCH_ONLY"


def test_a_record_claiming_its_own_evaluation_still_names_the_pending_one():
    # Flipping the flag by hand must not empty the blockers, because the
    # reference is what a reader can check and it still says pending.
    forged = prediction(independently_evaluated=True)
    assert "evaluation_pending_wp_f3" in tc.release_blockers(forged)


def test_the_manifest_says_plainly_that_nothing_is_validated():
    body = tc.manifest(tc.build_protocol(), {}, {}, {}, tc.Config())
    assert body["calibrated"] is True
    assert body["independently_evaluated"] is False
    assert body["test_evaluated"] is False
    assert body["test_calibrated"] is False
    assert "not a validated one" in body["not_validated"]
    assert body["label"] == "RESEARCH_ONLY"


def test_metrics_report_counts_with_every_reliability_bin():
    rng = np.random.default_rng(9)
    p = rng.random(2000)
    y = (rng.random(2000) < p).astype(float)
    table = tc.reliability(y, p, 10)
    assert table["bins"], "expected bins"
    assert sum(b["n"] for b in table["bins"]) == len(y)
    for row in table["bins"]:
        assert row["n"] > 0
        assert "gap" in row
