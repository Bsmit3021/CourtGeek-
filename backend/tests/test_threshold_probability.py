"""WP-F.2B.1: leakage, monotonicity, grouping and reproducibility."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import threshold_dataset as td
from backend.services.research import threshold_probability as tp
from backend.tests.research_env import require_lightgbm

require_lightgbm()

UTC = dt.timezone.utc
TRAIN_DAY = dt.datetime(2025, 12, 1, 0, 30, tzinfo=UTC)
VALIDATION_DAY = dt.datetime(2026, 2, 1, 0, 30, tzinfo=UTC)
TEST_DAY = dt.datetime(2026, 5, 1, 0, 30, tzinfo=UTC)


def item(start: dt.datetime, *, pts=20.0, reb=5.0, ast=4.0, minutes=30.0, dnp=False,
         game="g1", athlete="a1", cutoff=None) -> pb.Item:
    obs = pe.Observation(
        game_id=game, athlete_id=athlete, team_id=1, opponent_team_id=2,
        team_espn_id="1", date_utc=start.isoformat(), season=2026, season_type=2,
        did_not_play=dnp, minutes=0.0 if dnp else minutes,
        pts=None if dnp else pts, reb=None if dnp else reb, ast=None if dnp else ast,
        source_hash="h", franchise_game=True,
    )
    verdict = pe.RowVerdict(observation=obs)
    if dnp:
        verdict.exclude(pe.VALUE_TARGETS, pe.DID_NOT_PLAY)
    features = {n: 1.0 for n in pm.FEATURES}
    for stat, value in (("minutes", minutes), ("pts", pts), ("reb", reb), ("ast", ast)):
        for n in pf.WINDOWS:
            features[f"{stat}_l{n}_mean"] = value
    features.update({"is_home": 1.0, "season_type": 2.0, "rest_days": 2.0,
                     "team_changed_l10": 0.0, "games_with_team": 20.0,
                     "dnp_last_10_team_games": 0.0, "listed_last_10": 10.0})
    sample = pf.Sample(game_id=game, athlete_id=athlete, start=start,
                       cutoff=cutoff or (start - dt.timedelta(hours=4)),
                       features=features, window_reasons={3: [], 5: [], 10: []})
    return pb.Item(sample=sample, verdict=verdict)


def cohort(n: int, start: dt.datetime = TRAIN_DAY):
    """A spread of player-games, so a grid and a fit are both well defined."""
    return [item(start, pts=float(4 + (k % 30)), reb=float(1 + k % 12), ast=float(k % 9),
                 minutes=float(12 + k % 24), game=f"g{k // 8}", athlete=f"a{k}")
            for k in range(n)]


def extras_for(items, projected=28.0):
    return {i.key: {"pred_minutes_lgbm": projected, "pred_minutes_blend": projected - 1.0}
            for i in items}


# ------------------------------------------------------------------- inputs & leakage

def test_every_input_is_an_approved_pregame_name_or_declared_arithmetic():
    for stat in tp.TARGETS:
        for arm in tp.ARMS:
            tp.assert_inputs_safe(tp.inputs(stat, arm), stat)


@pytest.mark.parametrize("banned", ["minutes", "pts", "did_not_play", "starter",
                                    "total_points", "spread_home", "observed_at"])
def test_a_target_row_value_or_market_input_is_refused(banned):
    with pytest.raises(pf.LeakageError):
        tp.assert_inputs_safe([*tp.inputs("pts", "full_oof_cohort"), banned], "pts")


def test_the_actual_minutes_of_the_target_game_are_never_an_input():
    for stat in tp.TARGETS:
        for arm in tp.ARMS:
            assert "minutes" not in tp.inputs(stat, arm)
            assert all(not n.startswith("minutes_l") or n.endswith("_mean")
                       for n in tp.inputs(stat, arm))


def test_only_the_full_arm_reads_a_minutes_projection():
    assert tp.arm_uses_projection("full_oof_cohort")
    for arm in ("no_minutes_oof_cohort", "no_minutes_all_train"):
        assert not tp.arm_uses_projection(arm)
        assert not [n for n in tp.inputs("pts", arm) if "pred_minutes" in n]


def test_a_test_split_row_cannot_reach_a_fit():
    config = tp.Config()
    with pytest.raises(pf.LeakageError, match="test-split rows"):
        tp.forbid_test_rows([item(TRAIN_DAY), item(TEST_DAY, game="g2", athlete="a2")], config)


def test_training_rows_alone_pass_the_test_guard():
    tp.forbid_test_rows([item(TRAIN_DAY), item(VALIDATION_DAY, game="g2", athlete="a2")], tp.Config())


def test_a_dnp_row_never_reaches_the_design_matrix():
    rows = [item(TRAIN_DAY, pts=20.0), item(TRAIN_DAY, dnp=True, game="g2", athlete="a2")]
    eligible = td.eligible_items(rows, "pts")
    assert len(eligible) == 1
    with pytest.raises(ValueError, match="DNP row"):
        tp.build_rows(rows, "pts", "no_minutes_all_train", (9.5,), {})


def test_a_feature_cutoff_after_tip_off_is_refused_by_the_builder():
    leaky = item(TRAIN_DAY, cutoff=TRAIN_DAY + dt.timedelta(minutes=1))
    with pytest.raises(ValueError, match="after tip-off"):
        tp.build_rows([leaky], "pts", "no_minutes_all_train", (9.5,), {})


# ------------------------------------------------------------------- threshold columns

def test_the_declared_threshold_columns_are_exactly_the_ones_that_move():
    one = item(TRAIN_DAY)
    extras = extras_for([one])
    for stat in tp.TARGETS:
        for arm in tp.ARMS:
            tp.assert_threshold_columns(stat, arm, one, extras)


def test_an_undeclared_threshold_column_is_caught_not_trusted():
    """An incomplete declaration must fail, because it would void the constraint."""
    one = item(TRAIN_DAY)
    with pytest.raises(pf.LeakageError, match="undeclared threshold-dependent"):
        tp.assert_threshold_columns("pts", "no_minutes_all_train", one, extras_for([one]),
                                    declared=("threshold",))


def test_a_declared_column_that_never_moves_is_also_caught():
    """A constraint on a constant column is a declaration that has drifted."""
    one = item(TRAIN_DAY)
    with pytest.raises(pf.LeakageError, match="do not move"):
        tp.assert_threshold_columns(
            "pts", "no_minutes_all_train", one, extras_for([one]),
            declared=(*tp.threshold_names("pts", False), "minutes_l10_mean"))


def test_a_threshold_column_that_falls_instead_of_rising_is_refused():
    """A -1 constraint is only correct while the column increases with the line."""
    one = item(TRAIN_DAY)
    original = tp.row_threshold

    def inverted(context, it, stat, threshold):
        out = dict(original(context, it, stat, threshold))
        out["threshold"] = -float(threshold)
        return out

    tp.row_threshold = inverted
    try:
        with pytest.raises(pf.LeakageError, match="not increasing in the threshold"):
            tp.assert_threshold_columns("pts", "no_minutes_all_train", one, extras_for([one]))
    finally:
        tp.row_threshold = original


def test_every_threshold_column_carries_a_minus_one_constraint_and_nothing_else_does():
    for stat in tp.TARGETS:
        for arm in tp.ARMS:
            names = tp.inputs(stat, arm)
            constraints = tp.monotone_constraints(stat, arm)
            assert len(names) == len(constraints)
            declared = set(tp.threshold_names(stat, tp.arm_uses_projection(arm)))
            for name, c in zip(names, constraints):
                assert c == (-1 if name in declared else 0), name


def test_a_threshold_column_rises_with_the_threshold():
    one = item(TRAIN_DAY, pts=20.0)
    context = tp.row_context(one, "pts", extras_for([one])[one.key])
    low = tp.row_threshold(context, one, "pts", 5.5)
    high = tp.row_threshold(context, one, "pts", 25.5)
    for name in tp.threshold_names("pts", True):
        assert high[name] > low[name], name


# ------------------------------------------------------------------- rows and labels

def test_each_player_game_contributes_one_row_per_threshold():
    items = cohort(16)
    grid = (5.5, 10.5, 15.5)
    rows = tp.build_rows(items, "pts", "no_minutes_all_train", grid, {})
    assert len(rows) == len(items) * len(grid)
    assert rows.player_games == len(items)


def test_the_label_is_the_wp_f2a_outcome_rule():
    one = item(TRAIN_DAY, pts=20.0)
    rows = tp.build_rows([one], "pts", "no_minutes_all_train", (19.5, 20.5), {})
    assert rows.y.tolist() == [1.0, 0.0]


def test_a_whole_number_threshold_is_refused_by_the_shared_label_rule():
    with pytest.raises(ValueError, match="not a half-point"):
        tp.build_rows([item(TRAIN_DAY)], "pts", "no_minutes_all_train", (20.0,), {})


# ------------------------------------------------------------------- monotonicity

def test_a_fitted_model_never_raises_its_probability_as_the_threshold_rises():
    items = cohort(240)
    extras = extras_for(items)
    grid = tuple(float(t) + 0.5 for t in range(0, 34, 2))
    rows = tp.build_rows(items, "pts", "full_oof_cohort", grid, extras)
    config = tp.Config()
    params = config.params({"num_leaves": 15, "min_data_in_leaf": 50},
                           tp.monotone_constraints("pts", "full_oof_cohort"))
    model, _ = tp.fit(rows, params, 60)
    audit = tp.monotonicity_audit(model, items, "pts", grid, extras)
    assert audit["steps"] == len(items) * (len(grid) - 1)
    assert audit["violations"] == 0
    assert audit["monotone"] is True


def test_the_audit_reports_a_violation_rather_than_hiding_one():
    """A negative tolerance makes every flat step count: the audit must notice."""
    items = cohort(120)
    extras = extras_for(items)
    grid = (4.5, 9.5, 14.5)
    rows = tp.build_rows(items, "pts", "no_minutes_all_train", grid, extras)
    config = tp.Config()
    model, _ = tp.fit(rows, config.params({"num_leaves": 7, "min_data_in_leaf": 50},
                                          tp.monotone_constraints("pts", "no_minutes_all_train")), 20)
    strict = tp.monotonicity_audit(model, items, "pts", grid, extras, tolerance=-1.0)
    assert strict["violations"] > 0 and strict["monotone"] is False


def test_the_reference_is_exactly_monotone_by_construction():
    items = cohort(80)
    rows = tp.build_rows(items, "pts", "no_minutes_all_train", (5.5, 10.5, 20.5), {})
    l10 = tp.l10_of(rows, items, "pts")
    ref = tp.fit_normal_reference(rows, l10)
    p = tp.apply_normal(ref, rows, l10)
    for key in set(rows.item_keys):
        mask = np.array([k == key for k in rows.item_keys])
        order = np.argsort(rows.thresholds[mask])
        series = p[mask][order]
        assert np.all(np.diff(series) <= 0)


# ------------------------------------------------------------------- grouping

def test_the_bootstrap_resamples_games_not_rows():
    items = cohort(32)
    rows = tp.build_rows(items, "pts", "no_minutes_all_train", (5.5, 10.5, 15.5), {})
    out = tp.clustered_bootstrap(rows, np.full(len(rows), 0.4), np.full(len(rows), 0.5), 50, 11)
    assert out["unit"] == "game"
    assert out["games"] == rows.games < rows.player_games < out["rows"]


def test_one_player_games_thresholds_are_one_cluster():
    items = cohort(8)
    rows = tp.build_rows(items, "pts", "no_minutes_all_train", (5.5, 10.5, 15.5), {})
    per_key = {}
    for key, game in zip(rows.item_keys, rows.game_ids):
        per_key.setdefault(key, set()).add(game)
    assert all(len(games) == 1 for games in per_key.values())


def test_a_player_games_rows_never_straddle_two_splits():
    """They share a start, so the chronological split cannot divide them."""
    items = [item(TRAIN_DAY, game="g1", athlete="a1"),
             item(VALIDATION_DAY, game="g2", athlete="a2")]
    parts = pb.split(items, tp.Config().baseline)
    seen = {}
    for name, rows in parts.items():
        for i in rows:
            assert seen.setdefault(i.key, name) == name


# ------------------------------------------------------------------- reproducibility

def test_two_identical_fits_give_identical_probabilities():
    items = cohort(160)
    extras = extras_for(items)
    grid = (4.5, 9.5, 14.5, 19.5)
    rows = tp.build_rows(items, "reb", "full_oof_cohort", grid, extras)
    config = tp.Config()
    params = config.params({"num_leaves": 15, "min_data_in_leaf": 50},
                           tp.monotone_constraints("reb", "full_oof_cohort"))
    a, _ = tp.fit(rows, params, 40)
    b, _ = tp.fit(rows, params, 40)
    assert np.array_equal(a.predict(rows), b.predict(rows))


def test_the_design_matrix_is_order_independent_per_player_game():
    items = cohort(24)
    extras = extras_for(items)
    grid = (5.5, 10.5)
    forward = tp.build_rows(items, "ast", "full_oof_cohort", grid, extras)
    backward = tp.build_rows(list(reversed(items)), "ast", "full_oof_cohort", grid, extras)
    index = {(k, t): n for n, (k, t) in enumerate(zip(backward.item_keys, backward.thresholds))}
    for n, (k, t) in enumerate(zip(forward.item_keys, forward.thresholds)):
        assert np.array_equal(forward.X[n], backward.X[index[(k, t)]])
        assert forward.y[n] == backward.y[index[(k, t)]]


def test_a_round_tripped_model_predicts_the_same_values():
    items = cohort(120)
    extras = extras_for(items)
    rows = tp.build_rows(items, "pts", "full_oof_cohort", (9.5, 19.5), extras)
    config = tp.Config()
    model, _ = tp.fit(rows, config.params({"num_leaves": 15, "min_data_in_leaf": 50},
                                          tp.monotone_constraints("pts", "full_oof_cohort")), 25)
    again = tp.ProbabilityModel.from_string("pts", "full_oof_cohort", model.to_string())
    assert np.allclose(model.predict(rows), again.predict(rows))


def test_a_model_refuses_rows_built_for_another_arm():
    items = cohort(80)
    extras = extras_for(items)
    full = tp.build_rows(items, "pts", "full_oof_cohort", (9.5,), extras)
    plain = tp.build_rows(items, "pts", "no_minutes_all_train", (9.5,), extras)
    config = tp.Config()
    model, _ = tp.fit(full, config.params({"num_leaves": 7, "min_data_in_leaf": 50},
                                          tp.monotone_constraints("pts", "full_oof_cohort")), 10)
    with pytest.raises(ValueError, match="model inputs do not match"):
        model.predict(plain)


# ------------------------------------------------------------------- honesty of the labels

def test_nothing_in_this_module_claims_calibration_or_validation():
    assert tp.CALIBRATED is False
    assert tp.LABEL == "RESEARCH_ONLY"
    m = tp.manifest({}, {}, {}, tp.Config())
    assert m["calibrated"] is False
    assert m["test_evaluated"] is False
    assert "no accuracy is claimed" in m["not_validated"]


def test_the_ece_key_says_it_is_uncalibrated():
    y = np.array([0.0, 1.0, 1.0, 0.0])
    p = np.array([0.1, 0.8, 0.7, 0.2])
    assert "ece_uncalibrated" in tp.probability_metrics(y, p)
    assert "ece" not in tp.probability_metrics(y, p)
