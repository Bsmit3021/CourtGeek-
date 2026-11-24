"""WP-F.3: the freeze binds, tiers carry their support, and a replay is not a forecast.

The tests that matter most here are the ones that make dishonesty fail rather
than merely discourage it: a criterion edited after the fact, a model swapped
after a bad result, a thin tier printed as a success rate, and a holdout
labelled as a forecast that was issued.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from backend.tests.research_env import require_lightgbm

require_lightgbm()

from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import prospective_protocol as pr  # noqa: E402
from backend.services.research import threshold_calibration as tc  # noqa: E402
from backend.services.research import threshold_evaluation as te  # noqa: E402
from backend.services.research import threshold_probability as tp  # noqa: E402
from backend.tests.test_threshold_probability import item  # noqa: E402

UTC = dt.timezone.utc
STAT = "pts"
GRID = (4.5, 9.5, 14.5, 19.5, 24.5)


@pytest.fixture
def frozen(tmp_path):
    """A freeze document over a real artifact file, plus its digest."""
    model = tmp_path / "model.txt"
    model.write_text("tree\nversion=v4\n")
    document = te.freeze(
        model_paths={STAT: model}, grids={s: GRID for s in te.TARGETS},
        hyperparameters={s: {"num_leaves": "31"} for s in te.TARGETS},
        rounds={s: 100 for s in te.TARGETS},
        calibration={"method": "none"},
        test_key_digests={s: f"digest-{s}" for s in te.TARGETS},
        test_counts={s: 3975 for s in te.TARGETS},
        provenance={"warehouse_sha256": "abc"})
    return document, te.freeze_sha256(document), {STAT: model}


# ------------------------------------------------------------------- the freeze binds


def test_the_freeze_verifies_when_nothing_has_changed(frozen):
    document, digest, paths = frozen
    report = te.verify_freeze(document, digest, paths)
    assert report["freeze_sha256"] == digest
    assert report["selection_unchanged"] is True


def test_an_edited_acceptance_criterion_breaks_the_freeze(frozen):
    """A criterion changed after the fact is the failure mode this exists for."""
    document, digest, paths = frozen
    document["acceptance_criteria"]["thresholds"]["max_ece"] = 0.99
    with pytest.raises(te.FreezeViolation, match="contract has changed"):
        te.verify_freeze(document, digest, paths)


def test_a_swapped_model_artifact_breaks_the_freeze(frozen):
    document, digest, paths = frozen
    paths[STAT].write_text("tree\nversion=v4\nDIFFERENT\n")
    with pytest.raises(te.FreezeViolation, match="artifacts changed"):
        te.verify_freeze(document, digest, paths)


def test_an_extra_or_missing_artifact_breaks_the_freeze(frozen, tmp_path):
    document, digest, paths = frozen
    other = tmp_path / "other.txt"
    other.write_text("x")
    with pytest.raises(te.FreezeViolation, match="frozen artifacts"):
        te.verify_freeze(document, digest, {**paths, "reb": other})


def test_changing_the_selected_arm_breaks_the_freeze(frozen):
    document, digest, paths = frozen
    document["selection"]["arm"] = "full_oof_cohort"
    # The digest check fires first, which is itself the point: the selection
    # cannot be edited without the document announcing it.
    with pytest.raises(te.FreezeViolation):
        te.verify_freeze(document, digest, paths)


def test_the_selection_guard_catches_an_arm_change_that_kept_its_digest(frozen):
    document, _, paths = frozen
    document["selection"]["arm"] = "full_oof_cohort"
    with pytest.raises(te.FreezeViolation, match="not the primary arm"):
        te.verify_freeze(document, te.freeze_sha256(document), paths)


def test_the_selection_guard_catches_a_calibration_change(frozen):
    document, _, paths = frozen
    document["selection"]["calibration_method"] = "isotonic"
    with pytest.raises(te.FreezeViolation, match="not the selected one"):
        te.verify_freeze(document, te.freeze_sha256(document), paths)


def test_the_freeze_records_the_criteria_as_predeclared(frozen):
    document, _, _ = frozen
    criteria = document["acceptance_criteria"]
    assert criteria["declared_before_test_access"] is True
    assert criteria["thresholds"]["max_ece"] == pr.ECE_MAX
    assert criteria["thresholds"]["max_monotonicity_violations"] == 0
    assert "publication" not in criteria["what_a_pass_authorises"].lower().split()[0]
    assert "NOT publication" in criteria["what_a_pass_authorises"]


def test_the_freeze_pins_inputs_constraints_and_the_ban_list(frozen):
    document, _, _ = frozen
    features = document["feature_definitions"]
    assert features["inputs"][STAT] == list(tp.inputs(STAT, te.PRIMARY_ARM))
    assert features["monotone_constraints"][STAT] == list(tp.monotone_constraints(STAT, te.PRIMARY_ARM))
    assert set(features["banned"]) == set(pf.BANNED_FEATURES)
    assert "starter" in features["forbidden_tokens"]


def test_the_reserved_test_split_identity_is_checked(frozen):
    document, _, _ = frozen
    items = [item(dt.datetime(2026, 5, 1, 0, 30, tzinfo=UTC), game="g1", athlete="a1")]
    with pytest.raises(te.FreezeViolation, match="held-out population has changed"):
        te.assert_test_identity(document, STAT, items)


def test_a_matching_test_split_identity_passes(frozen):
    document, _, _ = frozen
    items = [item(dt.datetime(2026, 5, 1, 0, 30, tzinfo=UTC), game="g1", athlete="a1")]
    document["reserved_test_split"]["keys_sha256"][STAT] = tp.keys_digest(items)
    te.assert_test_identity(document, STAT, items)


# ------------------------------------------------- a replay is never a forecast


def test_a_holdout_artifact_may_not_claim_to_be_prospective():
    te.assert_not_prospective({"prospective": False, "result_kind": te.RESULT_KIND})
    with pytest.raises(te.ProspectiveMisrepresentation, match="exactly False"):
        te.assert_not_prospective({"prospective": True, "result_kind": te.RESULT_KIND})


@pytest.mark.parametrize("field", ["issued_at_utc", "issued_before_tipoff", "forecast"])
def test_a_field_implying_an_issued_record_is_refused(field):
    with pytest.raises(te.ProspectiveMisrepresentation, match=field):
        te.assert_not_prospective({"prospective": False, "result_kind": te.RESULT_KIND, field: "x"})


def test_the_result_kind_must_say_holdout():
    with pytest.raises(te.ProspectiveMisrepresentation, match="result_kind"):
        te.assert_not_prospective({"prospective": False, "result_kind": "prospective_forecast"})


def test_the_manifest_carries_the_distinction_and_refuses_to_be_a_forecast():
    body = te.manifest({"a": 1}, "d", {}, {}, {}, {}, {})
    assert body["prospective"] is False
    assert body["result_kind"] == te.RESULT_KIND
    assert "issued" in body["distinction"]
    assert body["published"] is False
    assert body["action_pill_enabled"] is False
    assert body["test_split_now_spent"] is True


# --------------------------------------------------------------- tiers and support


def _tier_inputs(n_per_game: int, games: int, p_value: float, hit_rate: float, seed: int = 0):
    rng = np.random.default_rng(seed)
    p, y, gids, keys = [], [], [], []
    for g in range(games):
        for k in range(n_per_game):
            p.append(p_value)
            y.append(float(rng.random() < hit_rate))
            gids.append(f"g{g}")
            keys.append(f"g{g}:a{k}")
    return np.array(p), np.array(y), gids, keys


def test_a_tier_with_enough_rows_and_games_is_qualified():
    p, y, gids, keys = _tier_inputs(10, 150, 0.80, 0.78)
    rows = te.tier_table(p, y, gids, keys, te.Criteria(), reps=200)
    tier = next(r for r in rows if r["tier"] == [0.75, 0.85])
    assert tier["rows"] == 1500 and tier["distinct_games"] == 150
    assert tier["qualified"] is True
    assert tier["observed_frequency_ci95"][0] < tier["observed_frequency"] < tier["observed_frequency_ci95"][1]


def test_a_tier_with_too_few_distinct_games_is_not_qualified_however_many_rows():
    """The hazard this guards: 2,000 rows from 10 games is 10 observations."""
    p, y, gids, keys = _tier_inputs(200, 10, 0.90, 0.9)
    rows = te.tier_table(p, y, gids, keys, te.Criteria(), reps=200)
    tier = next(r for r in rows if r["tier"] == [0.85, 0.95])
    assert tier["rows"] == 2000
    assert tier["distinct_games"] == 10
    assert tier["qualified"] is False
    assert "support below the predeclared minimum" in tier["note"]


def test_a_tier_with_too_few_rows_is_not_qualified():
    p, y, gids, keys = _tier_inputs(1, 120, 0.97, 0.97)
    rows = te.tier_table(p, y, gids, keys, te.Criteria(), reps=200)
    tier = next(r for r in rows if r["tier"] == [0.95, 1.0])
    assert tier["rows"] == 120 and tier["qualified"] is False


def test_an_empty_tier_reports_nothing_rather_than_zero():
    p, y, gids, keys = _tier_inputs(10, 120, 0.55, 0.5)
    rows = te.tier_table(p, y, gids, keys, te.Criteria(), reps=100)
    top = next(r for r in rows if r["tier"] == [0.95, 1.0])
    assert top["rows"] == 0
    assert top["observed_frequency"] is None and top["mean_predicted"] is None


def test_every_tier_states_that_an_estimate_is_not_a_success_rate():
    p, y, gids, keys = _tier_inputs(10, 150, 0.80, 0.78)
    rows = te.tier_table(p, y, gids, keys, te.Criteria(), reps=100)
    populated = [r for r in rows if r["rows"]]
    assert populated
    for row in populated:
        assert "not an established success rate" in row["reading"]


def test_the_tier_interval_resamples_games_not_rows():
    """Row-level resampling would shrink the interval by sqrt(rows per game)."""
    p, y, gids, keys = _tier_inputs(20, 120, 0.80, 0.78, seed=3)
    clustered = te.tier_table(p, y, gids, keys, te.Criteria(), reps=400)
    tier = next(r for r in clustered if r["tier"] == [0.75, 0.85])
    lo, hi = tier["observed_frequency_ci95"]
    naive = 1.96 * np.sqrt(0.78 * 0.22 / len(y))
    assert (hi - lo) > 2 * naive, "a game-clustered interval must be wider than a row-level one"


def test_tier_edges_cover_the_unit_interval_without_gaps_or_overlap():
    edges = te.TIERS
    assert edges[0][0] == 0.50 and edges[-1][1] == 1.00
    for (_, high), (low, _) in zip(edges, edges[1:]):
        assert high == low


def test_the_under_view_is_the_complement_of_both_probability_and_outcome():
    p = np.array([0.2, 0.75, 0.9])
    y = np.array([0.0, 1.0, 1.0])
    q, z = te.under_view(p, y)
    assert np.allclose(q, [0.8, 0.25, 0.1])
    assert np.allclose(z, [1.0, 0.0, 0.0])


# -------------------------------------------------------------- threshold coverage


def _rows(thresholds, y, keys=None, games=None):
    thresholds = np.asarray(thresholds, dtype=float)
    n = len(thresholds)
    return tp.Rows(stat=STAT, arm=te.PRIMARY_ARM, names=("threshold",),
                   X=np.zeros((n, 0)), y=np.asarray(y, dtype=float), thresholds=thresholds,
                   item_keys=tuple(keys or [f"k{i}" for i in range(n)]),
                   game_ids=tuple(games or [f"g{i}" for i in range(n)]), starts=tuple())


def test_a_thin_threshold_is_unsupported_rather_than_served():
    thresholds = [4.5] * 300 + [9.5] * 10
    y = [1.0, 0.0] * 150 + [1.0, 0.0] * 5
    coverage = te.threshold_coverage(_rows(thresholds, y), (4.5, 9.5), te.Criteria())
    assert coverage["supported"] == [4.5]
    assert coverage["unsupported"][0]["threshold"] == 9.5
    assert coverage["unsupported"][0]["reason"] == "insufficient test rows"
    assert te.servable(coverage, 4.5) is True
    assert te.servable(coverage, 9.5) is False


def test_a_one_sided_threshold_is_unsupported():
    thresholds = [0.5] * 300
    coverage = te.threshold_coverage(_rows(thresholds, [1.0] * 300), (0.5,), te.Criteria())
    assert coverage["supported"] == []
    assert coverage["unsupported"][0]["reason"] == "one-sided outcomes"


def test_a_threshold_outside_the_grid_is_never_servable():
    thresholds = [4.5] * 300
    coverage = te.threshold_coverage(_rows(thresholds, [1.0, 0.0] * 150), (4.5,), te.Criteria())
    assert te.servable(coverage, 99.5) is False
    assert "rejected, not extrapolated" in coverage["outside_grid_rule"]


# --------------------------------------------------------------------- verdicts


def _comparison(upper: float, point: float = -0.02):
    return {"log_loss_difference": point, "log_loss_difference_ci95": [point - 0.01, upper]}


def _passing(**over):
    base = dict(
        test_metrics={"log_loss": 0.34, "brier": 0.11, "ece": 0.02},
        validation_log_loss=0.35,
        comparisons={"normal_l10": _comparison(-0.01), "train_rate": _comparison(-0.10)},
        monotonicity={"violations": 0},
        tiers=[{"tier": [0.5, 0.65], "qualified": True}],
        subgroups={"home": {"qualified": True, "log_loss_minus_reference": -0.01}},
        criteria=te.Criteria())
    base.update(over)
    return base


def test_a_clean_result_passes():
    body = te.verdict(STAT, **_passing())
    assert body["verdict"] == "PASS"
    assert body["fail_reasons"] == [] and body["shortfalls"] == []
    assert body["authorises"] == "entry into prospective validation under prospective_protocol"


def test_a_pass_never_authorises_publication_or_another_statistic():
    body = te.verdict(STAT, **_passing())
    assert "publication" in body["does_not_authorise"]
    assert "an Action Pill" in body["does_not_authorise"]
    assert "any other statistic" in body["does_not_authorise"]


def test_one_monotonicity_violation_fails_outright():
    body = te.verdict(STAT, **_passing(monotonicity={"violations": 1}))
    assert body["verdict"] == "FAIL"
    assert any("monotonicity" in r for r in body["fail_reasons"])


def test_calibration_error_above_the_gate_fails():
    body = te.verdict(STAT, **_passing(test_metrics={"log_loss": 0.34, "brier": 0.11, "ece": 0.05}))
    assert body["verdict"] == "FAIL"


def test_failing_to_beat_a_reference_fails_even_with_a_good_point_estimate():
    """A point estimate that looks good with an interval spanning zero is not evidence."""
    body = te.verdict(STAT, **_passing(comparisons={
        "normal_l10": _comparison(+0.001), "train_rate": _comparison(-0.10)}))
    assert body["verdict"] == "FAIL"
    assert any("normal_l10" in r for r in body["fail_reasons"])


def test_a_missing_comparison_fails_rather_than_being_skipped():
    body = te.verdict(STAT, **_passing(comparisons={"normal_l10": _comparison(-0.01)}))
    assert body["verdict"] == "FAIL"
    assert any("train_rate" in r for r in body["fail_reasons"])


def test_log_loss_degradation_beyond_the_gate_fails():
    body = te.verdict(STAT, **_passing(
        test_metrics={"log_loss": 0.50, "brier": 0.11, "ece": 0.02}, validation_log_loss=0.35))
    assert body["verdict"] == "FAIL"
    assert any("exceeds validation" in r for r in body["fail_reasons"])


def test_no_qualified_tier_is_inconclusive_not_a_pass():
    body = te.verdict(STAT, **_passing(tiers=[{"tier": [0.5, 0.65], "qualified": False}]))
    assert body["verdict"] == "INCONCLUSIVE"
    assert any("tier" in s for s in body["shortfalls"])


def test_a_qualified_subgroup_losing_to_the_reference_is_inconclusive():
    body = te.verdict(STAT, **_passing(subgroups={
        "home": {"qualified": True, "log_loss_minus_reference": +0.01}}))
    assert body["verdict"] == "INCONCLUSIVE"
    assert any("home" in s for s in body["shortfalls"])


def test_a_thin_subgroup_losing_to_the_reference_does_not_decide_anything():
    body = te.verdict(STAT, **_passing(subgroups={
        "rare": {"qualified": False, "log_loss_minus_reference": +0.5}}))
    assert body["verdict"] == "PASS"


def test_fail_beats_inconclusive_when_both_apply():
    body = te.verdict(STAT, **_passing(
        monotonicity={"violations": 3}, tiers=[{"tier": [0.5, 0.65], "qualified": False}]))
    assert body["verdict"] == "FAIL"


def test_each_statistic_is_judged_alone():
    verdicts = {"pts": te.verdict("pts", **_passing()),
                "reb": te.verdict("reb", **_passing(monotonicity={"violations": 2})),
                "ast": te.verdict("ast", **_passing(tiers=[{"tier": [0.5, 0.65], "qualified": False}]))}
    plan = te.recommendation(verdicts)
    assert plan["by_verdict"] == {"PASS": ["pts"], "FAIL": ["reb"], "INCONCLUSIVE": ["ast"]}
    assert plan["independence"].startswith("each statistic stands alone")


def test_a_failure_demands_a_fresh_holdout_rather_than_a_retry_on_this_one():
    verdicts = {"pts": te.verdict("pts", **_passing(monotonicity={"violations": 1}))}
    plan = te.recommendation(verdicts)
    assert "FRESH independent holdout" in plan["on_failure"]["action"]
    assert "spent" in plan["on_failure"]["action"]


def test_a_pass_still_blocks_publication_in_the_recommendation():
    plan = te.recommendation({"pts": te.verdict("pts", **_passing())})
    assert "Publication remains blocked" in plan["on_pass"]["action"]


# ------------------------------------------------------------- serving eligibility


def test_the_probability_is_declared_conditional_on_playing():
    coverage = {STAT: {"supported": [4.5], "range": [4.5, 4.5]}}
    contract = te.serving_contract(coverage, {STAT: {"verdict": "PASS"}})
    semantics = contract["probability_semantics"]
    assert semantics["conditional_on_playing"] is True
    assert semantics["quantity"] == "P(stat > threshold | the player plays)"
    assert "P(plays) x" in semantics["unconditional_form"]
    assert contract["publication"].startswith("blocked")


def test_an_unsupported_threshold_is_refused_not_extrapolated():
    coverage = {STAT: {"supported": [4.5], "range": [4.5, 4.5]}}
    contract = te.serving_contract(coverage, {STAT: {"verdict": "PASS"}})
    assert contract["unsupported_threshold_behaviour"]["rule"] == "refuse"
    assert "never extrapolated" in contract["unsupported_threshold_behaviour"]["detail"]


def test_a_point_projection_may_accompany_but_never_derive_the_probability():
    contract = te.serving_contract({STAT: {"supported": [], "range": None}},
                                   {STAT: {"verdict": "INCONCLUSIVE"}})
    projections = contract["point_projections"]
    assert projections["may_accompany"] is True
    assert "independently generated" in projections["condition"]
    assert "deriving a point projection from the threshold probabilities" in projections["forbidden"]


def test_dnp_and_missing_data_abstain_rather_than_guess():
    contract = te.serving_contract({STAT: {"supported": [], "range": None}},
                                   {STAT: {"verdict": "FAIL"}})
    handling = contract["dnp_and_missing_data"]
    assert "never entered as a zero" in handling["dnp"]
    assert handling["missing_history"].startswith("abstain")


def test_starter_bench_is_declared_unavailable_with_its_reason():
    slices = te.slice_definitions()
    assert "starter_bench" in slices["unavailable"]
    assert "post-game box-score field" in slices["unavailable"]["starter_bench"]
    assert "starter_bench" not in slices["available"]


def test_the_slices_a_row_lands_in_are_pregame_facts_only():
    one = item(dt.datetime(2026, 5, 1, 0, 30, tzinfo=UTC))
    names = te.row_slices(one, 9.5, 14.5)
    assert "home" in names or "away" in names
    assert any(n.startswith("minutes_") for n in names)
    assert any(n.startswith("dnp_l10_") for n in names)
    assert "threshold_low" in names


# ------------------------------------------------------- prospective readiness


def test_the_readiness_audit_reuses_the_existing_machinery():
    gap = te.prospective_gap()
    joined = " ".join(gap["already_in_place"])
    assert "pregame_snapshots" in joined and "prospective_protocol" in joined
    assert "timing_violations" in joined


def test_the_extension_adds_no_service_or_dependency():
    gap = te.prospective_gap()
    assert "a new service" in gap["explicitly_not_needed"]
    assert "a new dependency" in gap["explicitly_not_needed"]
    assert any("threshold_probabilities" in change["change"] for change in gap["smallest_safe_extension"])


def test_back_filling_a_holdout_prediction_is_forbidden():
    gap = te.prospective_gap()
    assert "back-filled" in gap["blocking_rule"]


def test_the_population_verdict_does_not_claim_representativeness():
    body = te.population_representativeness({"a": 1}, {"b": 2}, {STAT: {"supported": [4.5]}})
    assert "NOT a substitute for prospective capture" in body["verdict"]
    assert body["known_differences"]
