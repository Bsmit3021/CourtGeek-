"""Step 8D.0 pipeline readiness: test isolation, candidate categories, joint population, frozen reloads.

Small `tmp_path` warehouses go through the real eligibility, feature and
Step 8B split code. Needs the research extra; see research_env.
"""
from __future__ import annotations

import dataclasses
import os
import gzip
import hashlib
import json
import subprocess
import re
from pathlib import Path

import numpy as np
import pytest

from backend.tests.research_env import require_lightgbm  # noqa: E402

require_lightgbm()

from backend.scripts import research_player_pipeline_readiness as script  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.services.research import player_pipeline_readiness as pr  # noqa: E402
from backend.services.research import player_stats_lgbm as ps  # noqa: E402
from backend.tests.test_player_baselines import by_key, items  # noqa: E402
from backend.tests.test_player_eligibility import balanced_game, row, team, wh  # noqa: E402,F401
from backend.tests.test_player_participation_lgbm import CONFIG as PCONFIG, VERIFIED, day, season  # noqa: E402

CONFIG = PCONFIG.baseline                       # train to day 61, validation to day 76, test after
ROOT = Path(__file__).resolve().parents[2]
SMALL = {"num_leaves": 4, "min_data_in_leaf": 5}


def parts(rs):
    return pb.datasets(pb.split(rs, CONFIG))


@pytest.fixture()
def rows(wh):
    season(wh)
    return items(wh, VERIFIED)


def extra_athletes(wh):
    """gone: leaves after day 40; moved: listed by team 3 on day 45; hurt: misses days 41-43 after an injury DNP."""
    a, b = season(wh)
    c = team(wh, "3")
    for d in range(0, 90):
        gid = f"g{d:03d}"
        if d <= 40:
            row(wh, gid, "gone", a, b)
            row(wh, gid, "moved", a, b)
        if d <= 39 or d >= 44:
            row(wh, gid, "hurt", a, b)
        if d == 40:
            row(wh, gid, "hurt", a, b, dnp=1)
    balanced_game(wh, "t045", day(45), c, b, hour=6)
    row(wh, "t045", "moved", c, b)
    return a, b, c


# --------------------------------------------------------------------------- isolation


class TestTestIsolation:
    def test_rows_at_or_after_validation_end_are_refused(self, rows):
        late = [i for i in rows if i.sample.start >= CONFIG.boundaries[1]]
        assert late
        with pytest.raises(pf.LeakageError, match="validation_end"):
            pr.assert_pre_test(late[:1], CONFIG)
        with pytest.raises(pf.LeakageError):
            pr.reconcile_candidates(rows, {"validation": parts(rows)["participation"]["validation"]}, {}, CONFIG)
        with pytest.raises(pf.LeakageError):
            pr.absent_records(rows, set(), {}, CONFIG)
        pr.assert_pre_test(pr.pre_test(rows, CONFIG), CONFIG)

    def test_the_audit_does_not_change_when_test_rows_change(self, wh):
        season(wh)
        before = pr.reconcile_candidates(pr.pre_test(items(wh, VERIFIED), CONFIG),
                                         _splits(items(wh, VERIFIED)), {}, CONFIG)
        with wh.transaction() as c:                    # flip every test-window label
            c.execute("UPDATE courtgeek_player_games SET did_not_play = 1 - did_not_play WHERE date_utc >= ?",
                      (CONFIG.validation_end,))
        after_rows = items(wh, VERIFIED)
        after = pr.reconcile_candidates(pr.pre_test(after_rows, CONFIG), _splits(after_rows), {}, CONFIG)
        assert json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True)

    def test_stored_prediction_files_with_test_rows_are_refused(self, tmp_path):
        path = tmp_path / "p.csv.gz"
        with gzip.open(path, "wt") as f:
            f.write("split,key,start,y,lightgbm\nvalidation,g:a,t,1,0.5\ntest,g:b,t,0,0.4\n")
        with pytest.raises(SystemExit, match="non-validation"):
            script.read_stored(path)


def _splits(rs):
    d = parts(rs)["participation"]
    return {"train": d["train"], "validation": d["validation"]}


# --------------------------------------------------------------------------- candidates


class TestCandidates:
    def test_absent_candidates_are_categorised_and_never_labelled(self, wh):
        extra_athletes(wh)
        rs = pr.pre_test(items(wh, VERIFIED), CONFIG)
        games = {i.sample.game_id for i in rs}
        reasons = {("g040", "hurt"): "LEFT ANKLE SPRAIN"}
        recs = {(r["game_id"], r["athlete_id"]): r for r in pr.absent_records(rs, games, reasons, CONFIG)}
        assert all(r["availability"] == "unknown" for r in recs.values())
        gone = [r for (g, a), r in recs.items() if a == "gone"]
        assert len(gone) == 10                          # one team-1 window of 10 games, then not a candidate
        assert {r["category"] for r in gone} == {"not_listed_again_before_validation_end"}
        moved = sorted(g for (g, a) in recs if a == "moved")
        assert moved == [f"g{d:03d}" for d in range(41, 46)]
        assert {recs[(g, "moved")]["category"] for g in moved} == {"next_listed_by_other_team"}
        hurt = sorted(g for (g, a) in recs if a == "hurt")
        assert hurt == ["g041", "g042", "g043"]
        assert recs[("g041", "hurt")]["category"] == "returned_to_same_team"
        assert recs[("g041", "hurt")]["team_games_until_next"] == 2
        assert recs[("g041", "hurt")]["last_pregame_status"] == "dnp_injury_or_illness"
        # The absent candidates add no labelled rows: every item is a stored box-score line.
        keys = {i.key for i in rs}
        assert not any(f"{g}:{a}" in keys for g, a in recs)
        assert len(recs) == pp.pregame_only_candidates(rs, games)

    def test_missed_rows_carry_a_pregame_reason(self, wh):
        a, b, c = extra_athletes(wh)
        balanced_game(wh, "t050", day(50), a, b, hour=6)
        row(wh, "t050", "moved", a, b)                  # back with team 1 after the team-3 game
        row(wh, "t050", "newbie", a, b)                 # first listing ever
        rs = pr.pre_test(items(wh, VERIFIED), CONFIG)
        target = [i for i in rs if i.sample.game_id == "t050"]
        missed = {r["key"]: r["reason"] for r in pr.missed_records(target, rs, CONFIG)}
        assert missed["t050:moved"] == "latest_listing_other_team"
        assert missed["t050:newbie"] == "no_earlier_listing"
        assert "t050:s1" not in missed

    def test_reconciliation_totals_add_up(self, wh):
        extra_athletes(wh)
        rs = pr.pre_test(items(wh, VERIFIED), CONFIG)
        doc = pr.reconcile_candidates(rs, _splits(items(wh, VERIFIED)), {}, CONFIG)
        for s in ("train", "validation"):
            x = doc[s]
            assert x["pregame_candidates"] + x["missed"]["total"] == x["labelled_rows"]
            assert sum(x["missed"]["by_reason"].values()) == x["missed"]["total"]
            ab = x["absent_candidates"]
            assert sum(ab["by_retrospective_category"].values()) == ab["total"]
            assert sum(ab["by_last_pregame_status"].values()) == ab["total"]
            assert ab["availability"] == "unknown"

    @pytest.mark.parametrize("reason,cls", [
        ("COACH'S DECISION", "coach_decision"), ("REST", "rest"), ("SUSPENDED BY LEAGUE", "suspension"),
        ("NOT WITH TEAM - G LEAGUE ASSIGNMENT", "not_with_team"), ("PERSONAL REASONS", "not_with_team"),
        ("TRADE PENDING", "not_with_team"), ("LEFT KNEE INJURY MANAGEMENT", "injury_or_illness"),
        ("ILLNESS", "injury_or_illness"), (None, "unspecified"), ("  ", "unspecified")])
    def test_dnp_reason_classes(self, reason, cls):
        assert pr.dnp_class(reason) == cls and cls in pr.DNP_CLASSES


# --------------------------------------------------------------------------- joint population


class TestJointPopulation:
    def test_the_conditional_population_is_the_played_part_of_the_joint_one(self, rows):
        d = parts(rows)
        for split in ("train", "validation"):
            joint = pr.joint_population(d["participation"][split])
            compat = pr.compatibility(d["participation"][split], {s: d[s][split] for s in pr.STATS}, joint)
            for s, x in compat["stats"].items():
                assert x["conditional_population_is_joint_played"], (split, s, x)
                assert x["value_eligible_outside_participation"] == 0
            assert all(i.sample.window_ok(10) for i in joint["ready"])
            for x in compat["stats"].values():
                assert x["joint_rows"] + x["ready_excluded"] == compat["ready_full_l10_window"]
                assert sum(x["ready_excluded_by_reason"].values()) == x["ready_excluded"]

    def test_a_dnp_row_stays_in_the_joint_population_and_scores_zero(self, rows):
        joint = pr.joint_population(parts(rows)["participation"]["validation"])
        dnp = [i for i in joint["pts"] if i.verdict.observation.did_not_play]
        assert dnp and all(pr.outcome(i, "pts") == 0.0 for i in dnp)
        assert all(pe.DID_NOT_PLAY in i.verdict.reasons["pts"] for i in dnp)

    def test_label_quality_exclusions_other_than_dnp_leave_the_joint_population(self, rows):
        i = parts(rows)["participation"]["validation"][0]
        clone = dataclasses.replace(i.verdict, reasons={**i.verdict.reasons, "pts": [pe.PENDING_CORRECTION]})
        assert not pr.stat_clean(pb.Item(i.sample, clone), "pts")
        assert pr.stat_clean(pb.Item(i.sample, dataclasses.replace(
            i.verdict, reasons={"pts": [pe.DID_NOT_PLAY]})), "pts")


# --------------------------------------------------------------------------- frozen artifacts


def write_artifacts(wh, rs, tmp_path):
    """Small stand-ins for the 8B/8C artifact directories, in the stored formats."""
    d = parts(rs)
    dirs = {k: tmp_path / k for k in ("8b", "8c1", "8c2", "8c3")}
    for p in dirs.values():
        p.mkdir()
    train = d["participation"]["train"]
    part, _ = pp.fit(train, PCONFIG.params(SMALL), 20)
    (dirs["8c3"] / "model.txt").write_text(part.to_string())
    model_sha = pr.sha256_file(dirs["8c3"] / "model.txt")
    (dirs["8c3"] / "calibrator.json").write_text(json.dumps(
        {"applies_to_model_sha256": model_sha, "chosen": "none",
         "calibrators": {"none": {"method": "none", "params": {}}}}))
    (dirs["8c3"] / "artifact_hashes.json").write_text(json.dumps({"sha256": {
        "model.txt": model_sha, "calibrator.json": pr.sha256_file(dirs["8c3"] / "calibrator.json")}}))
    _, logistic = pb.participation_candidates(train, CONFIG)
    (dirs["8b"] / "logistic_model.json").write_text(json.dumps({"train": dataclasses.asdict(logistic)}))
    mtrain = d["minutes"]["train"]
    minutes, _ = pm.fit(mtrain, pm.Config().params({"objective": "regression_l1", **SMALL}), 20)
    (dirs["8c1"] / "model.txt").write_text(minutes.to_string())
    w = ps.fit_blend(mtrain)
    (dirs["8c2"] / "minutes_projection.json").write_text(json.dumps(
        {"minutes_model_sha256": pr.sha256_file(dirs["8c1"] / "model.txt"),
         "blend_weights_full_train": dict(zip(("intercept", "l3", "l5", "l10"), w))}))
    opponent = of.load(wh.conn)
    for s in ps.TARGETS:
        srows = d[s]["train"]
        extras = {i.key: {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b)}
                  for i, a, b in zip(srows, minutes.predict(srows), ps.apply_blend(w, srows))}
        for k, v in of.context(srows, *opponent).items():
            extras[k].update(v)
        model, _ = ps.fit_stat(s, pr.STAT_VARIANT, srows, extras, pm.Config().params({"objective": "regression",
                                                                                       **SMALL}), 20)
        (dirs["8c2"] / s).mkdir()
        (dirs["8c2"] / s / f"model_{pr.STAT_VARIANT}.txt").write_text(model.booster.model_to_string())
    return dirs, opponent, {"participation": part, "minutes": minutes}


class TestFrozenArtifacts:
    def test_models_reload_from_files_and_predict_identically(self, wh, rows, tmp_path):
        dirs, _, fitted = write_artifacts(wh, rows, tmp_path)
        models = pr.load_models(dirs)
        val = parts(rows)["participation"]["validation"]
        assert np.array_equal(pr.participation_lgbm(models, val), fitted["participation"].predict(val))
        mval = parts(rows)["minutes"]["validation"]
        assert np.array_equal(models.minutes.predict(mval), fitted["minutes"].predict(mval))
        assert set(models.hashes) >= {"8c3/model.txt", "8c1/model.txt", "8b/logistic_model.json"}

    def test_a_calibrator_for_another_model_is_refused(self, wh, rows, tmp_path):
        dirs, _, _ = write_artifacts(wh, rows, tmp_path)
        doc = json.loads((dirs["8c3"] / "calibrator.json").read_text())
        (dirs["8c3"] / "calibrator.json").write_text(json.dumps({**doc, "applies_to_model_sha256": "0" * 64}))
        with pytest.raises(ValueError, match="calibrator"):
            pr.load_models(dirs)

    def test_a_tampered_artifact_is_refused(self, wh, rows, tmp_path):
        dirs, _, _ = write_artifacts(wh, rows, tmp_path)
        (dirs["8c3"] / "calibrator.json").write_text((dirs["8c3"] / "calibrator.json").read_text() + " ")
        with pytest.raises(ValueError, match="artifact_hashes"):
            pr.load_models(dirs)

    def test_a_minutes_projection_from_another_model_is_refused(self, wh, rows, tmp_path):
        dirs, _, _ = write_artifacts(wh, rows, tmp_path)
        doc = json.loads((dirs["8c2"] / "minutes_projection.json").read_text())
        (dirs["8c2"] / "minutes_projection.json").write_text(json.dumps({**doc, "minutes_model_sha256": "x"}))
        with pytest.raises(ValueError, match="8C.1"):
            pr.load_models(dirs)

    def test_reproduce_flags_drift_and_missing_rows(self, rows):
        val = parts(rows)["participation"]["validation"][:5]
        stored = {i.key: {"p": 0.5} for i in val}
        assert pr.reproduce(stored, val, np.full(5, 0.5 + 1e-7), "p")["ok"]
        assert not pr.reproduce(stored, val, np.full(5, 0.5 + 1e-5), "p")["ok"]
        with pytest.raises(ValueError, match="no stored"):
            pr.reproduce({}, val, np.zeros(5), "p")


# --------------------------------------------------------------------------- dry run


class TestDryRun:
    def test_unconditional_expectation_is_p_times_conditional_on_identical_rows(self, wh, rows, tmp_path):
        dirs, opponent, _ = write_artifacts(wh, rows, tmp_path)
        models = pr.load_models(dirs)
        prow = parts(rows)["participation"]["validation"]
        joint = pr.joint_population(prow)
        every = pr.pre_test(rows, CONFIG)
        candidate, _ = pp.population_audit(every)
        out = pr.dry_run(models, prow, joint, opponent, candidate, CONFIG, pb.season_starts(every), 20, 1)
        extras = pr.extras_for(models, joint["ready"], opponent)
        for s in pr.STATS:
            r = joint[s]
            p = pr.participation_lgbm(models, r)
            c = pr.conditional_lgbm(models, s, r, extras)
            y = np.array([pr.outcome(i, s) for i in r])
            assert out["stats"][s]["unconditional"]["lightgbm_pipeline"] == pb.regression_metrics(y, p * c)
            p8 = pr.participation_8b(models, r, CONFIG)
            assert out["stats"][s]["unconditional"]["step8b_pipeline"] == pb.regression_metrics(
                y, p8 * pr.conditional_8b(s, r))
            assert out["stats"][s]["joint_rows"] == len(r)
            assert out["stats"][s]["dnp"] + out["stats"][s]["played"] == len(r)
        assert out["participation_on_joint_population"]["n"] == len(joint["ready"])

    def test_the_dry_run_refuses_test_rows(self, wh, rows, tmp_path):
        dirs, opponent, _ = write_artifacts(wh, rows, tmp_path)
        test = parts(rows)["participation"]["test"]
        with pytest.raises(pf.LeakageError):
            pr.dry_run(pr.load_models(dirs), test, pr.joint_population(test), opponent, {}, CONFIG, {}, 5, 1)

    def test_8b_conditional_baselines_use_predicted_never_actual_minutes(self, rows):
        r = parts(rows)["reb"]["validation"][:20]
        expected = [pb.window_mean(i, "reb", 10) / pb.window_mean(i, "minutes", 10) * pb.window_mean(i, "minutes", 5)
                    for i in r]
        assert np.allclose(pr.conditional_8b("reb", r), expected)


# --------------------------------------------------------------------------- protocol and CI


class TestProtocol:
    def test_protocol_is_deterministic_and_binds_models_and_test_keys(self):
        a = pr.protocol({"8c3/model.txt": "abc"}, {"participation": "d1"})
        b = pr.protocol({"8c3/model.txt": "abc"}, {"participation": "d1"})
        assert script.canonical(a) == script.canonical(b)
        assert a["frozen_inputs"]["model_files_sha256"] == {"8c3/model.txt": "abc"}
        assert script.canonical(a) != script.canonical(pr.protocol({"8c3/model.txt": "abd"}, {"participation": "d1"}))
        assert {"GO", "NO_GO", "INCONCLUSIVE"} <= set(a["decision"])
        assert "no sportsbook data as an input" in a["rules"]
        assert "NOT a perfectly blind holdout" in a["prior_test_exposure"]["nature_of_evaluation"]
        assert len(a["prior_test_exposure"]["accidental_exposures_step8d0"]) == 2
        assert a["decision"]["order"].startswith("evaluate NO_GO first")
        assert any("no model reselection" in r for r in a["rules"])

    def test_every_lightgbm_test_file_runs_in_the_ci_research_job(self):
        """A research test file left out of the research job would silently skip in the backend job."""
        needs = sorted(p.name for p in (ROOT / "backend/tests").glob("test_*.py")
                       if re.search(r"^require_lightgbm\(\)", p.read_text(), re.M))
        assert "test_player_participation_lgbm.py" in needs and "test_player_pipeline_readiness.py" in needs
        for name in needs:
            assert script.ci_lists(name), f"{name} is not in the CI research job"


# =========================================================================== Step 8D.1 one-shot evaluation
# Kept in this file so the CI research job (LightGBM required) runs them without a workflow change.

from backend.scripts import research_player_pipeline_evaluation as escript  # noqa: E402
from backend.services.research import player_pipeline_evaluation as pv  # noqa: E402


def ci(lo, hi):
    return {"rmse_difference_ci95": [lo, hi], "log_loss_difference_ci95": [lo, hi]}


def results(part=(-0.02, -0.01), rmse=((-0.2, -0.1),) * 4, ece=0.01, gap=0.5, mean=10.0, sub=0.0):
    stats = {}
    for s, (lo, hi) in zip(pr.STATS, rmse):
        stats[s] = {"unconditional_lightgbm_vs_step8b": ci(lo, hi),
                    "unconditional_calibration": {"lightgbm_pipeline": {
                        "max_decile_abs_gap": gap, "deciles": [{"n": 10, "mean_observed": mean}]}},
                    "unconditional_subgroups": {"g": {"reliable": True, "rmse_difference": sub,
                                                      "step8b_pipeline": {"rmse": 1.0}},
                                                "small": {"reliable": False, "rmse_difference": 9.0,
                                                          "step8b_pipeline": {"rmse": 1.0}}}}
    return {"participation": {"lightgbm_vs_step8b": ci(*part), "lightgbm": {"calibration": {"ece": ece}}},
            "stats": stats}


class TestDecision:
    @pytest.mark.parametrize("lo,hi,state", [(-0.2, -0.1, "better"), (0.1, 0.2, "worse"), (-0.1, 0.1, "not_shown"),
                                             (-0.1, 0.0, "not_shown"), (0.0, 0.1, "not_shown")])
    def test_endpoint_states_follow_the_protocol(self, lo, hi, state):
        assert pv.state(lo, hi) == state

    def test_go_when_every_condition_holds(self):
        assert pv.decide(results(), True)["verdict"] == "GO"

    def test_no_go_is_checked_first(self):
        r = results(rmse=((0.1, 0.2),) + ((-0.2, -0.1),) * 3)
        d = pv.decide(r, True)
        assert d["verdict"] == "NO_GO" and d["no_go_conditions"]["any_primary_endpoint_worse"]
        assert pv.decide(results(), False)["verdict"] == "NO_GO"
        assert pv.decide(results(part=(-0.01, 0.01)), True)["verdict"] == "NO_GO"

    def test_inconclusive_otherwise(self):
        assert pv.decide(results(rmse=((-0.2, -0.1),) * 2 + ((-0.1, 0.1),) * 2), True)["verdict"] == "INCONCLUSIVE"
        assert pv.decide(results(ece=0.031), True)["verdict"] == "INCONCLUSIVE"
        assert pv.decide(results(gap=1.01), True)["verdict"] == "INCONCLUSIVE"
        assert pv.decide(results(sub=0.051), True)["verdict"] == "INCONCLUSIVE"

    def test_boundaries_are_inclusive_where_the_protocol_says_so(self):
        assert pv.decide(results(ece=0.03, gap=1.0, sub=0.05), True)["verdict"] == "GO"
        assert pv.decide(results(rmse=((-0.2, -0.1),) * 3 + ((-0.1, 0.1),)), True)["verdict"] == "GO"


class TestScoringPath:
    def test_scores_the_test_split_with_identical_rows_and_counts(self, wh, tmp_path):
        season(wh)
        rows = items(wh, VERIFIED)
        dirs, opponent, _ = write_artifacts(wh, rows, tmp_path)
        models = pr.load_models(dirs)
        d = parts(rows)
        test = d["participation"]["test"]
        joint = pr.joint_population(test)
        candidate, _ = pp.population_audit(rows)
        out = pv.score(models, test, joint, opponent, candidate, CONFIG, pb.season_starts(rows), 20, 1)
        assert out["split"] == "test" and out["participation"]["n"] == len(test)
        for s in pr.STATS:
            assert out["stats"][s]["joint_rows"] == len(joint[s])
        decision = pv.decide(out, True)
        assert decision["verdict"] in ("GO", "NO_GO", "INCONCLUSIVE")
        ex = pv.exclusions(test, test, joint)
        for s in pr.STATS:
            assert (sum(ex[s]["excluded_window_by_reason"].values()) + sum(ex[s]["excluded_label_quality_by_reason"].values())
                    + ex[s]["evaluated"]) == len(test)

    def test_without_the_flag_dry_run_still_refuses_test_rows(self, wh, tmp_path):
        season(wh)
        rows = items(wh, VERIFIED)
        dirs, opponent, _ = write_artifacts(wh, rows, tmp_path)
        test = parts(rows)["participation"]["test"]
        with pytest.raises(pr.LeakageError):
            pr.dry_run(pr.load_models(dirs), test, pr.joint_population(test), opponent, {}, CONFIG, {}, 5, 1)


class TestGates:
    def test_a_wrong_protocol_hash_stops_before_any_warehouse_row_is_read(self, tmp_path, monkeypatch):
        ready = tmp_path / "ready"
        ready.mkdir()
        (ready / "protocol.json").write_text(json.dumps({"version": pv.PROTOCOL_VERSION,
                                                         "frozen_inputs": {"model_files_sha256": {}}}))
        (ready / "warehouse.json").write_text(json.dumps({"sqlite_sha256": "x"}))
        (tmp_path / "w.sqlite").write_text("")
        monkeypatch.setattr(escript.base, "load", lambda *a, **k: pytest.fail("warehouse rows read"))
        with pytest.raises(SystemExit, match="gate failed"):
            escript.run(tmp_path / "w.sqlite", tmp_path / "out", "0" * 64, "ci", {}, [], readiness=ready,
                       dirs={"8b": tmp_path, "8c1": tmp_path, "8c2": tmp_path, "8c3": tmp_path})
        g = json.loads((tmp_path / "out" / "gates.json").read_text())
        assert g["test_scored"] is False and not g["gates"]["protocol_sha256_matches_approved"]["pass"]

    def test_an_existing_output_directory_is_refused(self, tmp_path):
        (tmp_path / "out").mkdir()
        with pytest.raises(SystemExit, match="runs once"):
            escript.run(tmp_path / "w", tmp_path / "out", "x", "ci", {}, [])


# --------------------------------------------------------------------------- Step 8D.2 uncertainty research

from backend.services.research import player_uncertainty as pu  # noqa: E402

SYN_CUT = "2026-01-09T12:00:00+00:00"           # inside the synthetic validation window


class TestUncertaintyTemporalIsolation:
    def test_spent_test_rows_are_refused_everywhere(self, rows):
        late = [i for i in rows if i.sample.start >= CONFIG.boundaries[1]]
        with pytest.raises(pf.LeakageError, match="spent"):
            pu.assert_development(late[:1], CONFIG)
        with pytest.raises(pf.LeakageError):
            pu.validation_halves(late[:1], CONFIG, SYN_CUT)
        with pytest.raises(pf.LeakageError):
            pu.fit_candidate("minutes", late, {}, pm.Config().params(SMALL), 5, {"objective": "quantile", "alpha": 0.5},
                             CONFIG)

    def test_candidates_fit_on_training_rows_only(self, rows):
        val = parts(rows)["minutes"]["validation"]
        with pytest.raises(pf.LeakageError, match="training rows only"):
            pu.fit_candidate("minutes", val, {}, pm.Config().params(SMALL), 5, {"objective": "regression"}, CONFIG)

    def test_validation_halves_are_ordered_and_embargoed(self, rows):
        val = parts(rows)["minutes"]["validation"]
        h = pu.validation_halves(val, CONFIG, SYN_CUT)
        assert h["val_early"] and h["val_late"]
        pu.assert_before(h["val_early"], h["val_late"], "halves")
        gap = min(i.sample.start for i in h["val_late"]) - max(i.sample.start for i in h["val_early"])
        assert gap >= pu.EMBARGO
        with pytest.raises(pf.LeakageError, match="validation rows only"):
            pu.validation_halves(parts(rows)["minutes"]["train"], CONFIG, SYN_CUT)


class TestCalibrationLeakage:
    def test_fit_after_or_overlapping_evaluation_is_refused(self, rows):
        h = pu.validation_halves(parts(rows)["minutes"]["validation"], CONFIG, SYN_CUT)
        with pytest.raises(pf.LeakageError, match="fit rows reach"):
            pu.assert_before(h["val_late"], h["val_early"], "reversed")
        with pytest.raises(pf.LeakageError):
            pu.assert_before(h["val_early"], h["val_early"][:1], "overlap")

    def test_evaluation_labels_do_not_move_calibration_objects(self):
        rng = np.random.default_rng(0)
        cal_r = rng.normal(size=500)
        a = pu.residual_offsets(cal_r, 0.8)
        # evaluation residuals never enter: offsets depend on the calibration scores alone
        assert pu.residual_offsets(cal_r.copy(), 0.8) == a
        p, y = rng.uniform(0, 10, 300), rng.uniform(0, 10, 300)
        assert pu.fit_linear(p, y) == pu.fit_linear(p.copy(), y.copy())


class TestIntervalArithmetic:
    def test_coverage_counts_closed_intervals(self):
        c = pu.coverage(np.array([0, 1, 2, 3]), np.array([0, 2, 0, 4]), np.array([1, 3, 2, 5]))
        assert c["coverage"] == 0.5 and c["below"] == 0.5 and c["above"] == 0.0 and c["mean_width"] == 1.25
        with pytest.raises(ValueError):
            pu.coverage(np.array([1.0]), np.array([2.0]), np.array([1.0]))

    def test_conformal_quantile_finite_sample_rank(self):
        s = np.arange(1, 10, dtype=float)                   # n = 9
        assert pu.conformal_quantile(s, 0.5) == 5.0         # ceil(10*0.5) = 5
        assert pu.conformal_quantile(s, 0.9) == 9.0         # ceil(10*0.9) = 9
        assert pu.conformal_quantile(s, 0.95) == float("inf")

    def test_split_conformal_reaches_nominal_coverage_on_exchangeable_data(self):
        rng = np.random.default_rng(1)
        r = rng.standard_t(4, size=4000)
        cal, ev = r[:2000], r[2000:]
        for level in pu.LEVELS:
            q = pu.absolute_offset(cal, level)
            assert abs(pu.coverage(ev, -q * np.ones_like(ev), q * np.ones_like(ev))["coverage"] - level) < 0.03
            lo, hi = pu.residual_offsets(cal, level)
            assert abs(pu.coverage(ev, lo * np.ones_like(ev), hi * np.ones_like(ev))["coverage"] - level) < 0.03

    def test_cqr_widens_an_undercovering_band(self):
        y = np.linspace(-3, 3, 101)
        e = pu.cqr_offset(y, -np.ones_like(y), np.ones_like(y), 0.9)
        assert e > 0 and pu.coverage(y, -1 - e + 0 * y, 1 + e + 0 * y)["coverage"] >= 0.9

    def test_quantile_columns_and_sorting(self):
        assert pu.quantile_columns(0.8) == (0.1, 0.9) and pu.quantile_columns(0.5) == (0.25, 0.75)
        assert (pu.sort_quantiles(np.array([[3.0, 1.0, 2.0]])) == [[1.0, 2.0, 3.0]]).all()

    def test_isotonic_and_platt_are_monotone_and_deterministic(self):
        rng = np.random.default_rng(2)
        p = rng.uniform(0.05, 0.95, 400)
        y = (rng.uniform(size=400) < p ** 1.5).astype(float)
        kx, ky = pu.pav(p, y)
        assert (np.diff(ky) >= -1e-12).all()
        ab = pu.fit_platt(p, y)
        assert ab == pu.fit_platt(p, y) and np.all(np.diff(pu.apply_platt(ab, np.sort(p))) >= 0)


class TestUncertaintyReproducibility:
    def test_quantile_candidate_is_bitwise_reproducible(self, rows):
        train = parts(rows)["minutes"]["train"]
        params = pm.Config().params(SMALL)
        fit = lambda: pu.fit_candidate("minutes", train, {}, params, 10, {"objective": "quantile", "alpha": 0.9}, CONFIG)
        a, b = fit(), fit()
        assert a.model_to_string() == b.model_to_string()
        assert np.array_equal(pu.predict(a, "minutes", train, {}), pu.predict(b, "minutes", train, {}))

    def test_coverage_bootstrap_is_seeded(self, rows):
        val = parts(rows)["minutes"]["validation"]
        y = np.array([i.y("minutes") for i in val])
        lo, hi = y - 1, y + (np.arange(len(y)) % 2) - 0.5
        hi = np.maximum(hi, lo)
        assert pu.coverage_ci(val, y, lo, hi, 50, 7) == pu.coverage_ci(val, y, lo, hi, 50, 7)


# --------------------------------------------------------------------------- Step 8D.3C pregame inference

import datetime as _dt  # noqa: E402

from backend.scripts import research_pregame_inference as infer_script  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402

TARGET_TIP = _dt.datetime(2026, 1, 30, 0, 0, tzinfo=_dt.timezone.utc)   # day 90, after the synthetic season
TARGET = "999000"


@pytest.fixture(scope="module")
def frozen():
    return infer_script.frozen_models()


def _history(wh, rs_, drop_games=(), drop_rows=()):
    verdicts = [i.verdict for i in rs_ if i.verdict.observation.game_id not in drop_rows]
    home = {str(r[0]): int(r[1]) for r in wh.conn.execute("SELECT game_id, home_team_id FROM games")}
    games, fixtures = of.load(wh.conn)
    fixtures = {g: f for g, f in fixtures.items() if g not in drop_games}
    rows_by: dict = {}
    for v in verdicts:
        rows_by.setdefault(v.observation.game_id, set()).add(v.observation.team_id)
    a, b = (int(r[0]) for r in wh.conn.execute("SELECT team_id FROM teams WHERE espn_id IN ('1','2') ORDER BY espn_id"))
    return pi.build_history(verdicts, {}, home, (games, fixtures), rows_by, {"1": a, "2": b})


def _schedule(extra=()):
    out = [{"game_id": f"g{d:03d}", "start": _dt.datetime(2025, 11, 1, tzinfo=_dt.timezone.utc) + _dt.timedelta(days=d),
            "state": "post", "status_name": "STATUS_FINAL", "season_type": 2, "teams": ["1", "2"]} for d in range(90)]
    out.append({"game_id": TARGET, "start": TARGET_TIP, "state": "pre", "status_name": "STATUS_SCHEDULED",
                "season_type": 2, "teams": ["1", "2"]})
    return out + list(extra)


def _snapshot(players=None, status=None):
    plist = players or [("s1", "1"), ("s2", "1"), ("r1", "1"), ("ghost", "1")]
    snap = {"schema_version": snaps.SCHEMA_VERSION, "window": "T-90",
            "captured_at_utc": snaps.iso(TARGET_TIP - _dt.timedelta(minutes=90)),
            "game": {"game_id": TARGET, "home_team_id": "1", "away_team_id": "2",
                     "scheduled_tipoff_utc": snaps.iso(TARGET_TIP), "state": "pre", "status_name": "STATUS_SCHEDULED"},
            "players": [{"athlete_id": a, "team_id": t, "team_membership": m if len(x) > 2 else "verified_pregame_roster",
                         "injury_status": (status or {}).get(a), "injury_match": "verified_id" if (status or {}).get(a) else "none_reported",
                         "injury_espn_date": None} for x in plist for a, t, *rest in [x] for m in [rest[0] if rest else None]]}
    snap["snapshot_sha256"] = snaps.content_sha256(snap)
    return snap


def _ticking(start, step=_dt.timedelta(seconds=1)):
    """Deterministic clock: start + step, start + 2*step, ... (a fresh sequence per call site)."""
    n = [0]

    def clock():
        n[0] += 1
        return start + n[0] * step
    return clock


def _predict(frozen, hist, snap=None, schedules=None, at=None, **kw):
    models, fz = frozen
    sched = schedules or {"1": _schedule(), "2": _schedule()}
    at = at or TARGET_TIP - _dt.timedelta(minutes=85)
    kw.setdefault("clock", _ticking(at))
    return pi.predict_game(snap or _snapshot(), models, hist, sched, at, fz, {"python": "test"}, **kw)


def _by(rec):
    return {p["athlete_id"]: p for p in rec["players"]}


class TestPregameInference:
    def test_frozen_hashes_and_schemas_verified(self, frozen):
        models, fz = frozen
        assert fz["ok"] and fz["model_hashes_match_protocol"] and all(fz["input_names_match_schema"].values())
        bad = json.loads(infer_script.PROTOCOL.read_text())
        bad["frozen_inputs"]["model_files_sha256"]["8c1/model.txt"] = "0" * 64
        schemas = {k: json.loads((script.DEFAULT_DIRS[k] / "feature_schema.json").read_text())
                   for k in ("8b", "8c1", "8c2", "8c3")}
        with pytest.raises(pi.InferenceRefused):
            pi.verify_frozen(models, bad, schemas)
        schemas["8c3"]["inputs"] = schemas["8c3"]["inputs"][::-1]
        with pytest.raises(pi.InferenceRefused):
            pi.verify_frozen(models, json.loads(infer_script.PROTOCOL.read_text()), schemas)

    def test_assembler_equals_training_features(self, wh, rows):
        hist = _history(wh, rows)
        for i in rows[-40:]:
            o = i.verdict.observation
            fx = hist.fixtures[o.game_id]
            r = pi.assemble(o.athlete_id, o.team_id, o.opponent_team_id, o.game_id, fx.home_team_id, fx.away_team_id,
                            i.sample.start, o.season_type, hist)
            assert r.sample.features == i.sample.features and r.sample.window_reasons == i.sample.window_reasons

    def test_candidates_come_only_from_the_snapshot(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows))
        assert set(_by(rec)) == {"s1", "s2", "r1", "ghost"}            # b1, b2, z have history but are not candidates
        assert _by(rec)["s1"]["status"] == "predicted"
        conflict = _snapshot([("s1", "1", "roster_conflict")])
        assert _by(_predict(frozen, _history(wh, rows), conflict))["s1"]["abstention_reasons"] == ["team_membership_roster_conflict"]

    def test_missing_history_abstains(self, wh, rows, frozen):
        g = _by(_predict(frozen, _history(wh, rows)))["ghost"]
        assert g["status"] == "abstained" and "participation_ineligible:insufficient_history" in g["abstention_reasons"]

    def test_missing_completed_game_abstains(self, wh, rows, frozen):
        hist = _history(wh, rows, drop_games={"g089"}, drop_rows={"g089"})
        hist.warehouse_game_ids.discard("g089")
        rec = _predict(frozen, hist)
        assert rec["freshness"]["1"]["status"] == "missing" and rec["freshness"]["1"]["missing_games"] == ["g089"]
        assert all(p["status"] == "abstained" for p in rec["players"])

    def test_back_to_back_box_score_not_ingested_is_stale(self, wh, rows, frozen):
        # yesterday's game (a back-to-back) is in `games` but its player rows have not been ingested
        hist = _history(wh, rows, drop_rows={"g089"})
        rec = _predict(frozen, hist)
        assert rec["freshness"]["1"]["status"] == "stale" and rec["freshness"]["1"]["stale_games"] == ["g089"]
        assert "own_team_history_stale" in _by(rec)["s1"]["abstention_reasons"]

    def test_game_inside_the_postgame_lag_is_not_required(self, wh, rows, frozen):
        late = {"game_id": "g_late", "start": TARGET_TIP - _dt.timedelta(hours=3), "state": "post",
                "status_name": "STATUS_FINAL", "season_type": 2, "teams": ["1", "3"]}
        rec = _predict(frozen, _history(wh, rows), schedules={"1": _schedule([late]), "2": _schedule()})
        assert rec["freshness"]["1"]["status"] == "usable"

    def test_unavailable_schedule_or_unmapped_team_abstains(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows), schedules={"1": None, "2": _schedule()})
        assert rec["freshness"]["1"]["status"] == "unknown" and _by(rec)["s1"]["status"] == "abstained"
        hist = _history(wh, rows)
        hist.espn_to_wh.pop("2")
        assert "team_identity_unmapped" in _by(_predict(frozen, hist))["s1"]["abstention_reasons"]

    def test_target_and_future_rows_never_change_features(self, wh, rows):
        hist = _history(wh, rows)
        a = pi.assemble("s1", hist.wh("1"), hist.wh("2"), TARGET, hist.wh("1"), hist.wh("2"), TARGET_TIP, 2, hist)
        fake = dataclasses.replace(rows[-1].verdict.observation, game_id=TARGET, athlete_id="s1",
                                   date_utc=snaps.iso(TARGET_TIP), minutes=99.0, pts=99.0)
        future = dataclasses.replace(fake, game_id="g200", date_utc="2026-02-05T00:00:00+00:00")
        hist.by_athlete["s1"] = hist.by_athlete["s1"] + [
            dataclasses.replace(rows[-1].verdict, observation=fake), dataclasses.replace(rows[-1].verdict, observation=future)]
        b = pi.assemble("s1", hist.wh("1"), hist.wh("2"), TARGET, hist.wh("1"), hist.wh("2"), TARGET_TIP, 2, hist)
        assert a.sample.features == b.sample.features
        with pytest.raises(pf.LeakageError):
            pi.assemble("s1", 1, 2, TARGET, 1, 2, TARGET_TIP, 2, hist, cutoff=TARGET_TIP + _dt.timedelta(minutes=1))

    def test_injury_status_is_carried_not_applied(self, wh, rows, frozen):
        hist = _history(wh, rows)
        plain = _by(_predict(frozen, hist))["s1"]
        out = _by(_predict(frozen, hist, _snapshot(status={"s1": "Out"})))["s1"]
        assert out["predictions"] == plain["predictions"]              # ESPN status never edits a model value
        assert out["source_status"]["espn_injury_status"] == "Out"
        assert out["flags"] == ["espn_out_but_model_p_play_above_0.5"]

    def test_post_tipoff_inference_and_bad_snapshot_are_refused(self, wh, rows, frozen):
        hist = _history(wh, rows)
        with pytest.raises(pi.InferenceRefused):
            _predict(frozen, hist, at=TARGET_TIP)
        bad = _snapshot()
        bad["players"][0]["team_id"] = "2"
        with pytest.raises(pi.InferenceRefused, match="hash"):
            _predict(frozen, hist, bad)

    def test_record_is_reproducible_and_immutable(self, wh, rows, frozen, tmp_path):
        hist = _history(wh, rows)
        a, b = _predict(frozen, hist), _predict(frozen, hist)
        assert a["record_sha256"] == b["record_sha256"] and pi.verify_record(a)
        p = pi.write_record(tmp_path, a)
        assert not os.access(p, os.W_OK)
        with pytest.raises(FileExistsError):
            pi.write_record(tmp_path, _predict(frozen, hist, at=TARGET_TIP - _dt.timedelta(minutes=80)))
        with pytest.raises(ValueError, match="verify"):
            pi.write_record(tmp_path / "x", dict(a, inferred_at_utc=snaps.iso(TARGET_TIP - _dt.timedelta(minutes=80))))
        tampered = json.loads(p.read_text())
        tampered["players"][0]["status"] = "predicted_x"
        assert not pi.verify_record(tampered)

    def test_minutes_is_labelled_a_conditional_median(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows))
        s1 = _by(rec)["s1"]["predictions"]
        assert "minutes_conditional_median_l1" in s1["conditional_on_playing"]
        assert "minutes_median_x_p_play" in s1["availability_adjusted"] and "median" in rec["notes"]["minutes"]


# --------------------------------------------------------------------------- Step 8D.3D warehouse top-up

import shutil  # noqa: E402
import sqlite3  # noqa: E402

from backend.services.research import warehouse_topup as wt  # noqa: E402
import validate_warehouse_integrity as wvi  # noqa: E402

FIXTURE = ROOT / "backend/tests/fixtures/espn_summary_final_401909876.json"
TOP_GID = "401909876"
TOP_START = _dt.datetime(2026, 1, 13, 2, 0, tzinfo=_dt.timezone.utc)      # the night before the target: a back-to-back


def _remap(obj, ids):
    if isinstance(obj, dict):
        return {k: (ids.get(v, v) if k == "id" and isinstance(v, str) else _remap(v, ids)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_remap(x, ids) for x in obj]
    return obj


def _top_payloads(start=TOP_START, score_delta=0):
    s = json.loads(FIXTURE.read_text())
    s = {**s, "header": _remap(s["header"], {"7": "1", "9": "2"}), "boxscore": _remap(s["boxscore"], {"7": "1", "9": "2"})}
    comp = s["header"]["competitions"][0]
    comp["date"] = start.strftime("%Y-%m-%dT%H:%MZ")
    s["header"]["season"] = {"year": 2026, "type": 2}
    ev = {"id": TOP_GID, "season": {"year": 2026, "type": 2},
          "competitions": [{"date": comp["date"], "status": comp["status"],
                            "competitors": [{**c, "score": str(int(c["score"]) + (score_delta if c["homeAway"] == "home" else 0)),
                                             "statistics": []} for c in comp["competitors"]],
                            "odds": [{"spread": -3.5}]}]}
    return ev, s


def _top_validator(base):
    """The real validator. Synthetic scope only: 2 franchises (not 30), this warehouse's own zero-minute baseline."""
    w = wvi.open_read_only(base)
    zero = [f"{g}:{a}:{h}" for g, a, h in w.conn.execute(
        "SELECT game_id, athlete_id, source_hash FROM courtgeek_player_games WHERE did_not_play = 0 AND minutes = 0")]
    w.conn.close()
    m = {**wvi.load_coverage_manifest(), "unavailable_games": [], "identity_omissions": [], "reconciliation_exceptions": [],
         "verified_zero_minute_appearances": zero}
    return wt.Validator(wvi.open_read_only, lambda w: [c for c in wvi.run_checks(w) if c.name != "conference_cover"],
                        wvi.run_player_checks, m)


TOP_DAYS = 12
TOP_TIP = _dt.datetime(2026, 1, 14, 0, 0, tzinfo=_dt.timezone.utc)
TOP_GAMES_START = _dt.datetime(2026, 1, 1, 0, 0, tzinfo=_dt.timezone.utc)


@pytest.fixture()
def top_base(wh, tmp_path):
    """A small warehouse that passes the real validator: 12 reconciling games between ESPN teams 1 and 2."""
    a, b = team(wh, "1", "West"), team(wh, "2", "West")
    for d in range(TOP_DAYS):
        gid = f"g{d:03d}"
        day = (TOP_GAMES_START + _dt.timedelta(days=d)).date().isoformat()
        with wh.transaction() as c:
            c.execute("INSERT INTO games (game_id, source, competition_id, season, season_type, date_utc, home_team_id, "
                      "away_team_id, home_score, away_score, fetched_at) VALUES (?, 'espn', 'nba', 2026, 2, ?, ?, ?, 10, 10, "
                      "'2026-01-20T00:00:00+00:00')", (gid, f"{day}T00:00:00+00:00", a, b))
        for k in range(5):
            row(wh, gid, f"p{k}", a, b, minutes=48.0, pts=2.0, reb=1.0, ast=1.0)
            row(wh, gid, f"q{k}", b, a, minutes=48.0, pts=2.0, reb=1.0, ast=1.0)
    row(wh, "g000", "z", a, b, minutes=0.0, pts=0.0, reb=0.0, ast=0.0)
    wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    wh.close()
    base = tmp_path / "base.sqlite"
    shutil.copyfile(wh.path, base)
    return base


def _top_snapshot():
    snap = {"schema_version": snaps.SCHEMA_VERSION, "window": "T-90",
            "captured_at_utc": snaps.iso(TOP_TIP - _dt.timedelta(minutes=90)),
            "game": {"game_id": TARGET, "home_team_id": "1", "away_team_id": "2",
                     "scheduled_tipoff_utc": snaps.iso(TOP_TIP), "state": "pre", "status_name": "STATUS_SCHEDULED"},
            "players": [{"athlete_id": a, "team_id": t, "team_membership": "verified_pregame_roster", "injury_status": None,
                         "injury_match": "none_reported", "injury_espn_date": None} for a, t in (("p0", "1"), ("q0", "2"))]}
    snap["snapshot_sha256"] = snaps.content_sha256(snap)
    return snap


def _top_schedule(team_extra=()):
    out = [{"game_id": f"g{d:03d}", "start": TOP_GAMES_START + _dt.timedelta(days=d), "state": "post",
            "status_name": "STATUS_FINAL", "season_type": 2, "teams": ["1", "2"]} for d in range(TOP_DAYS)]
    out.append({"game_id": TARGET, "start": TOP_TIP, "state": "pre", "status_name": "STATUS_SCHEDULED",
                "season_type": 2, "teams": ["1", "2"]})
    return out + list(team_extra)


def _top_sched(extra=(), state="post", start=TOP_START):
    g = {"game_id": TOP_GID, "start": start, "state": state, "status_name": "STATUS_FINAL", "season_type": 2,
         "teams": ["1", "2"]}
    return {"1": _top_schedule([g, *extra]), "2": _top_schedule([g])}


def _run_topup(base, tmp_path, *, ev=None, sm=None, sched=None, name="work"):
    e, s = _top_payloads()
    return wt.topup(base, tmp_path / name, expected_base_sha=wt.sha256_file(base), schedules=sched or _top_sched(),
                    cutoff=TOP_TIP, target_game=TARGET,
                    fetch_event=lambda g: wt.Fetched(ev if ev is not None else e, "2026-01-29T08:00:00Z"),
                    fetch_summary=lambda g: None if sm is False else wt.Fetched(sm or s, "2026-01-29T08:00:05Z"),
                    v=_top_validator(base))


def _hist_from(path):
    wh2 = infer_script.load_warehouse(path, _top_validator(path).manifest, [])
    return pi.build_history(wh2["verdicts"], wh2["unknown"], wh2["home"], wh2["opponent"], wh2["rows"], wh2["espn_to_wh"])


class TestWarehouseTopup:
    def test_base_validates_and_missing_game_is_planned(self, top_base, tmp_path):
        assert wt.validate(top_base, _top_validator(top_base))["ok"]
        r = _run_topup(top_base, tmp_path)
        assert r.record["plan"][TOP_GID] == {"state": "absent"}
        assert r.record["games_added"] == 1 and r.record["player_rows_added"] == 28 and not r.record["quarantined"]
        assert r.record["final_validation"]["ok"] and r.temp_path is not None

    def test_production_base_is_unchanged(self, top_base, tmp_path):
        before, mtime = wt.sha256_file(top_base), top_base.stat().st_mtime_ns
        r = _run_topup(top_base, tmp_path)
        assert wt.sha256_file(top_base) == before and top_base.stat().st_mtime_ns == mtime and r.record["base_unchanged"]
        assert r.record["base_warehouse_sha256"] == before != r.record["temp_warehouse_sha256"]

    def test_temp_copy_is_read_only_validated_and_has_no_odds(self, top_base, tmp_path):
        r = _run_topup(top_base, tmp_path)
        assert not os.access(r.temp_path, os.W_OK)
        assert wt.validate(r.temp_path, _top_validator(top_base), added=[TOP_GID], cutoff=TOP_TIP, target_game=TARGET)["ok"]
        w = wvi.open_read_only(r.temp_path)
        assert tuple(w.conn.execute("SELECT spread_home, ml_home FROM games WHERE game_id = ?", (TOP_GID,)).fetchone()) == (None, None)
        assert w.conn.execute("SELECT fetched_at FROM games WHERE game_id = ?", (TOP_GID,)).fetchone()[0] == "2026-01-29T08:00:00Z"

    def test_idempotent_and_deterministic(self, top_base, tmp_path):
        a, b = _run_topup(top_base, tmp_path, name="a"), _run_topup(top_base, tmp_path, name="b")
        c = _run_topup(top_base, tmp_path, name="a")                          # rerun into the same work dir
        assert a.record["temp_warehouse_sha256"] == b.record["temp_warehouse_sha256"] == c.record["temp_warehouse_sha256"]
        assert a.record["record_sha256"] == b.record["record_sha256"]
        w = wvi.open_read_only(c.temp_path)
        assert w.conn.execute("SELECT COUNT(*) FROM courtgeek_player_games WHERE game_id = ?", (TOP_GID,)).fetchone()[0] == 28

    def test_base_sha_mismatch_and_bad_base_are_refused(self, top_base, tmp_path):
        with pytest.raises(wt.TopupRefused, match="not the verified snapshot"):
            wt.topup(top_base, tmp_path / "w", expected_base_sha="0" * 64, schedules=_top_sched(), cutoff=TOP_TIP,
                     target_game=TARGET, fetch_event=lambda g: None, fetch_summary=lambda g: None,
                     v=_top_validator(top_base))

    def test_back_to_back_game_inside_the_lag_is_not_required(self, top_base, tmp_path):
        inside = TOP_TIP - _dt.timedelta(hours=3)
        need, _ = wt.required_games(_top_sched(start=inside), TOP_TIP, TARGET)
        assert TOP_GID not in need
        ev, sm = _top_payloads(start=inside)
        with pytest.raises(wt.TopupRefused, match="lag"):
            stage = tmp_path / "s.sqlite"
            shutil.copyfile(top_base, stage)
            wt.apply_game(stage, TOP_GID, wt.Fetched(ev, "x"), wt.Fetched(sm, "x"), TOP_TIP, TARGET, {"1": 1, "2": 2})

    def test_target_and_unsettled_games_are_never_ingested(self, top_base, tmp_path):
        need, unsettled = wt.required_games(_top_sched(state="in"), TOP_TIP, TARGET)
        assert TOP_GID not in need and unsettled[0]["game_id"] == TOP_GID and TARGET not in need
        with pytest.raises(wt.TopupRefused, match="target"):
            wt.apply_game(top_base, TARGET, None, wt.Fetched({}, "x"), TOP_TIP, TARGET, {})

    def test_incorrect_team_mapping_is_quarantined(self, top_base, tmp_path):
        ev, sm = _top_payloads()
        bad = _remap(ev, {"2": "99"})
        r = _run_topup(top_base, tmp_path, ev=bad)
        assert r.record["games_added"] == 0 and "team map" in r.record["quarantined"][0]["reason"]
        need = {TOP_GID: {"teams": ["1", "99"]}}
        w = wvi.open_read_only(top_base)
        assert wt.classify(w.conn, need, {"1": 1, "2": 2})[TOP_GID]["state"] == "unmapped"

    def test_missing_source_and_partial_rows_are_quarantined_not_inferred(self, top_base, tmp_path):
        r = _run_topup(top_base, tmp_path, sm=False)
        assert r.record["quarantined"] == [{"game_id": TOP_GID, "reason": "source unavailable"}] and r.record["games_added"] == 0
        w = wvi.open_read_only(top_base)
        g = w.conn.execute("SELECT game_id, home_team_id, away_team_id FROM games WHERE game_id = 'g010'").fetchone()
        w.conn.close()
        part = tmp_path / "partial.sqlite"
        shutil.copyfile(top_base, part)
        c = sqlite3.connect(part)
        c.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g010' AND team_id = ?", (int(g[2]),))
        c.commit(); c.close()
        w = wvi.open_read_only(part)
        state = wt.classify(w.conn, {"g010": {"teams": ["1", "2"]}}, {"1": int(g[1]), "2": int(g[2])})["g010"]["state"]
        assert state == "partial"                       # one side's rows only: never topped up, never completed by guess

    def test_reconciliation_failure_is_quarantined(self, top_base, tmp_path):
        ev, _ = _top_payloads(score_delta=7)            # team score disagrees with the players' points
        r = _run_topup(top_base, tmp_path, ev=ev)
        assert r.record["games_added"] == 0 and "stage validation failed" in r.record["quarantined"][0]["reason"]
        assert r.record["temp_warehouse_sha256"] == r.record["base_warehouse_sha256"]   # temp left exactly as base

    def test_source_data_change_for_existing_game_is_refused(self, top_base, tmp_path):
        r1 = _run_topup(top_base, tmp_path, name="one")
        ev, sm = _top_payloads(score_delta=1)
        stage = tmp_path / "stage2.sqlite"
        shutil.copyfile(r1.temp_path, stage)
        os.chmod(stage, 0o644)
        with pytest.raises(wt.TopupRefused, match="source data changed"):
            wt.apply_game(stage, TOP_GID, wt.Fetched(ev, "x"), wt.Fetched(sm, "x"), TOP_TIP, TARGET,
                          {"1": 1, "2": 2} | _hist_from(r1.temp_path).espn_to_wh)

    def test_duplicate_observations_are_not_created(self, top_base, tmp_path):
        r1 = _run_topup(top_base, tmp_path, name="one")
        stage = tmp_path / "again.sqlite"
        shutil.copyfile(r1.temp_path, stage)
        os.chmod(stage, 0o644)
        _, sm = _top_payloads()
        with pytest.raises(wt.TopupRefused):           # same game again: ingest writes nothing new -> refused
            wt.apply_game(stage, TOP_GID, None, wt.Fetched(sm, "x"), TOP_TIP, TARGET, _hist_from(r1.temp_path).espn_to_wh)
        val = wt.validate(stage, _top_validator(top_base))
        assert not val["duplicate_player_rows"] and not val["duplicate_games"]

    def test_new_unverified_zero_minute_rows_are_quarantined(self, top_base, tmp_path):
        ev, sm = _top_payloads()
        line = sm["boxscore"]["players"][0]["statistics"][0]["athletes"][0]
        keys = sm["boxscore"]["players"][0]["statistics"][0]["keys"]
        line["stats"] = ["0" if k == "minutes" else x for k, x in zip(keys, line["stats"])]
        r = _run_topup(top_base, tmp_path, sm=sm)
        assert r.record["games_added"] == 0 and r.record["quarantined"]

    def test_inference_abstains_then_recovers_after_verified_topup(self, top_base, tmp_path, frozen):
        models, fz = frozen
        at = TOP_TIP - _dt.timedelta(minutes=85)
        before = pi.predict_game(_top_snapshot(), models, _hist_from(top_base), _top_sched(), at, fz, {}, clock=_ticking(at))
        assert before["freshness"]["1"]["status"] == "missing" and before["counts"]["predicted"] == 0
        assert _by(before)["p0"]["abstention_reasons"] == ["own_team_history_missing"]
        r = _run_topup(top_base, tmp_path)
        after = pi.predict_game(_top_snapshot(), models, _hist_from(r.temp_path), _top_sched(), at, fz, {}, clock=_ticking(at))
        assert {t: x["status"] for t, x in after["freshness"].items()} == {"1": "usable", "2": "usable"}
        assert _by(after)["p0"]["status"] == "predicted" and _by(after)["q0"]["status"] == "predicted"
        assert "minutes_conditional_median_l1" in _by(after)["p0"]["predictions"]["conditional_on_playing"]


# --------------------------------------------------------------------------- Step 8D.3E end-to-end pipeline

from backend.scripts import research_pregame_pipeline as e2e  # noqa: E402


def _raw_schedule(parsed):
    """8D.3C `schedule_games` input shape, from the parsed test schedule."""
    return {"events": [{"id": g["game_id"], "date": snaps.iso(g["start"]), "seasonType": {"type": g["season_type"]},
                        "competitions": [{"date": snaps.iso(g["start"]),
                                          "status": {"type": {"state": g["state"], "name": g["status_name"]}},
                                          "competitors": [{"team": {"id": t}} for t in g["teams"]]}]} for g in parsed]}


def _e2e_sources(*, ev=None, sm=None, sched_at="2026-01-13T22:00:00Z", fail_summary=False, schedule=None):
    e, s = _top_payloads()
    sch = schedule or _top_sched()
    def summary(g):
        if fail_summary:
            raise ConnectionError("ESPN 503")
        return wt.Fetched(sm or s, "2026-01-13T22:00:05Z")
    return e2e.Sources(schedule=lambda t: wt.Fetched(_raw_schedule(sch[t]), sched_at) if t in sch else None,
                       event=lambda g: wt.Fetched(ev or e, "2026-01-13T22:00:01Z"), summary=summary)


@pytest.fixture()
def e2e_env(top_base, tmp_path, frozen):
    snap = tmp_path / "snap.json"
    snap.write_text(json.dumps(_top_snapshot()))
    v_ = _top_validator(top_base)

    def run(store="store", *, at=TOP_TIP - _dt.timedelta(minutes=85), replay=False, base=top_base, sha="auto", **src):
        return e2e.run_pipeline(snap, tmp_path / store, base, tmp_path / f"work-{store}", _e2e_sources(**src),
                                expected_base_sha=wt.sha256_file(top_base) if sha == "auto" else sha, replay=replay,
                                clock=_ticking(at, _dt.timedelta(milliseconds=1)), validator=v_, manifest=v_.manifest, specs=[], frozen=frozen)
    return run, tmp_path


class TestEndToEndPipeline:
    def test_complete_path_with_topup_is_authentic_and_immutable(self, e2e_env, top_base):
        run, tmp = e2e_env
        before = wt.sha256_file(top_base)
        r = run()
        assert r["status"] == "ok", r.get("reason")
        assert r["provenance"]["authentic_pregame"] is True
        assert r["counts"]["abstained"] == 0 and r["counts"]["complete"] + r["counts"]["partial"] == 2
        assert [a["game_id"] for a in r["topup_record"]["added_games"]] == [TOP_GID]
        assert r["prediction_record"].startswith("predictions/") and wt.sha256_file(top_base) == before
        rec = tmp / "store" / r["prediction_record"]
        assert not os.access(rec, os.W_OK) and pi.verify_record(json.loads(rec.read_text()))
        events = [e["event"] for e in snaps.Store(tmp / "store").events()]
        assert events[0] == "pipeline_started" and "topup_done" in events and events[-1] == "pipeline_done"
        assert list((tmp / "store" / "ops").glob("*.json"))

    def test_reproducible_values_across_stores(self, e2e_env):
        run, _ = e2e_env
        a, b = run("s1"), run("s2")
        assert a["prediction_values_sha256"] == b["prediction_values_sha256"]
        assert a["temp_warehouse_sha256"] == b["temp_warehouse_sha256"]

    def test_duplicate_prediction_is_skipped(self, e2e_env):
        run, _ = e2e_env
        assert run()["status"] == "ok" and run()["status"] == "duplicate_prediction_skipped"

    def test_post_tipoff_is_refused_and_replay_is_labelled(self, e2e_env):
        run, tmp = e2e_env
        assert run(at=TOP_TIP + _dt.timedelta(minutes=1))["status"] == "post_tipoff_refused"
        r = run(at=TOP_TIP + _dt.timedelta(hours=2), replay=True)
        assert r["status"] == "ok" and r["provenance"]["mode"] == "offline_replay"
        assert r["provenance"]["authentic_pregame"] is False and r["prediction_record"].startswith("replays/")

    def test_source_retrieved_after_tipoff_never_supports_a_pregame_record(self, e2e_env):
        run, _ = e2e_env
        late = snaps.iso(TOP_TIP + _dt.timedelta(minutes=5))
        assert run(sched_at=late)["status"] == "source_after_tipoff_refused"
        r = run("replay", replay=True, sched_at=late, at=TOP_TIP + _dt.timedelta(hours=1))
        assert r["provenance"]["all_sources_before_tipoff"] is False and r["provenance"]["authentic_pregame"] is False

    def test_unreconciled_game_gives_targeted_abstention(self, e2e_env):
        run, _ = e2e_env
        ev, _ = _top_payloads(score_delta=5)
        r = run(ev=ev)
        assert r["status"] == "ok" and r["topup_record"]["quarantined"] and r["counts"]["abstained"] == 2
        assert all("own_team_history_missing" in p["reasons"] for p in r["players"])

    def test_failed_source_request_abstains(self, e2e_env):
        run, tmp = e2e_env
        r = run(fail_summary=True)
        assert r["status"] == "ok" and r["topup_record"]["quarantined"][0]["reason"] == "source unavailable"
        assert "source_failure" in [e["event"] for e in snaps.Store(tmp / "store").events()]
        r2 = run("s2", schedule={"2": _top_sched()["2"]})          # team 1 schedule unavailable
        assert r2["freshness"]["1"]["status"] == "unknown"

    def test_missing_or_wrong_warehouse_release(self, e2e_env, tmp_path):
        run, _ = e2e_env
        assert run(base=tmp_path / "nope.sqlite", sha=None)["status"] == "warehouse_release_unavailable"
        assert run("s2", sha="0" * 64)["status"] == "warehouse_sha_mismatch"

    def test_interrupted_ingestion_never_reaches_inference(self, e2e_env, top_base, monkeypatch):
        run, tmp = e2e_env
        before = wt.sha256_file(top_base)
        monkeypatch.setattr(wt, "apply_game", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("killed mid-ingest")))
        r = run()
        assert r["status"] == "ingestion_interrupted" and r["base_unchanged"] and wt.sha256_file(top_base) == before
        assert not (tmp / "store" / "predictions").exists() and not list((tmp / "work-store").glob("stage-*"))

    def test_storage_failure_is_reported(self, e2e_env):
        run, tmp = e2e_env
        (tmp / "store").mkdir()
        (tmp / "store" / "predictions").write_text("not a directory")
        assert run()["status"] == "storage_failure"

    def test_incomplete_roster_is_logged(self, e2e_env):
        run, tmp = e2e_env
        snap = _top_snapshot()
        snap["coverage"] = {"rosters_missing": ["2"], "injury_report": "unavailable"}
        snap["snapshot_sha256"] = snaps.content_sha256({k: v for k, v in snap.items() if k != "snapshot_sha256"})
        (tmp / "snap.json").write_text(json.dumps(snap))
        run()
        ev = [e["event"] for e in snaps.Store(tmp / "store").events()]
        assert "roster_incomplete" in ev and "injury_report_unavailable" in ev

    def test_availability_classification(self):
        rec = {"freshness": {"1": {"status": "usable"}}, "players": [
            {"athlete_id": "a", "team_id": "1", "source_status": {"espn_injury_status": None},
             "predictions": {"participation_probability": 0.9, "conditional_on_playing": {
                 "minutes_conditional_median_l1": 30, "pts_conditional": 1, "reb_conditional": 1, "ast_conditional": 1}}},
            {"athlete_id": "b", "team_id": "1", "source_status": {"espn_injury_status": "Out"},
             "predictions": {"participation_probability": 0.2, "conditional_on_playing": {}}, "abstention_reasons": ["x"]},
            {"athlete_id": "c", "team_id": "1", "source_status": {"espn_injury_status": None}, "abstention_reasons": ["y"]}]}
        assert [r["availability"] for r in e2e.availability(rec)] == ["complete", "partial", "abstained"]


# --------------------------------------------------------------------------- CI: generated exports are optional for pregame loading

EXPORT = "predictions_validation.csv.gz"


@pytest.fixture()
def frozen_copy(tmp_path):
    """The frozen artifact directories as Git tracks them: no generated validation-prediction exports."""
    dirs = {}
    for k, d in script.DEFAULT_DIRS.items():
        dirs[k] = tmp_path / k
        shutil.copytree(d, dirs[k])
        for p in dirs[k].rglob("predictions*.csv.gz"):
            p.unlink()
    return dirs


def _predict_all(models, rs_):
    x = rs_[-30:]
    return np.concatenate([pr.participation_lgbm(models, x), models.minutes.predict(x)])


class TestOptionalGeneratedExports:
    def test_pregame_loader_works_without_exports_and_verifies_hashes(self, frozen_copy, monkeypatch):
        monkeypatch.setattr(script, "DEFAULT_DIRS", frozen_copy)
        models, fz = infer_script.frozen_models()
        assert fz["ok"] and fz["model_hashes_match_protocol"] and not (frozen_copy["8c3"] / EXPORT).exists()

    def test_predictions_unchanged(self, frozen_copy, rows):
        relaxed = pr.load_models(frozen_copy, require_generated_exports=False)
        reference = pr.load_models(script.DEFAULT_DIRS, require_generated_exports=False)
        assert relaxed.hashes == reference.hashes
        assert np.array_equal(_predict_all(relaxed, rows), _predict_all(reference, rows))

    def test_missing_or_modified_frozen_model_still_fails(self, frozen_copy):
        (frozen_copy["8c1"] / "model.txt").unlink()
        with pytest.raises(FileNotFoundError):
            pr.load_models(frozen_copy, require_generated_exports=False)

    def test_modified_participation_model_or_calibrator_fails(self, tmp_path, frozen_copy):
        p = frozen_copy["8c3"] / "model.txt"
        p.write_text(p.read_text() + "\n")
        with pytest.raises(ValueError):
            pr.load_models(frozen_copy, require_generated_exports=False)

    def test_modified_feature_schema_fails(self, frozen_copy):
        p = frozen_copy["8c3"] / "feature_schema.json"
        p.write_text(p.read_text().replace("RESEARCH_ONLY", "RESEARCH-ONLY"))
        with pytest.raises(ValueError, match="feature_schema.json"):
            pr.load_models(frozen_copy, require_generated_exports=False)

    def test_strict_default_rejects_missing_export(self, frozen_copy):
        with pytest.raises(FileNotFoundError):
            pr.load_models(frozen_copy)

    def test_modified_export_is_rejected_in_both_modes(self, frozen_copy):
        (frozen_copy["8c3"] / EXPORT).write_bytes(b"not the recorded export")
        for strict in (True, False):
            with pytest.raises(ValueError, match=EXPORT):
                pr.load_models(frozen_copy, require_generated_exports=strict)


# --------------------------------------------------------------------------- Step 8D.3F-B1: record creation timestamps


def _with_sources(snap, retrieved):
    s = dict(snap, sources={"schedule": {"retrieved_at": retrieved}, "rosters": {"1": {"retrieved_at": retrieved}},
                            "injuries": {"retrieved_at": None}})
    s.pop("snapshot_sha256")
    s["snapshot_sha256"] = snaps.content_sha256(s)
    return s


class TestRecordCreationTimestamp:
    def test_clock_order_and_schema(self, wh, rows, frozen):
        at = TARGET_TIP - _dt.timedelta(minutes=85)
        rec = _predict(frozen, _history(wh, rows), snap=_with_sources(_snapshot(), snaps.iso(at - _dt.timedelta(minutes=6))))
        t = rec["timing"]
        assert rec["schema_version"] == pi.UNRELEASED_SCHEMA and rec["timing_violations"] == []
        created = snaps.parse_time(rec["record_created_at_utc"])
        started, done = snaps.parse_time(t["inference_started_at_utc"]), snaps.parse_time(t["inference_completed_at_utc"])
        assert started < done < created < TARGET_TIP
        assert snaps.parse_time(t["feature_cutoff_utc"]) < created
        assert t["source_retrieved_at"] == {"injuries": None, "rosters.1": snaps.iso(at - _dt.timedelta(minutes=6)),
                                            "schedule": snaps.iso(at - _dt.timedelta(minutes=6))}
        assert rec["provenance"]["authentic_pregame"] is True and pi.verify_record(rec)

    def test_creation_time_is_in_the_hash(self, wh, rows, frozen):
        hist = _history(wh, rows)
        at = TARGET_TIP - _dt.timedelta(minutes=85)
        a = _predict(frozen, hist, clock=_ticking(at))
        b = _predict(frozen, hist, clock=_ticking(at, _dt.timedelta(seconds=2)))
        assert a["record_created_at_utc"] != b["record_created_at_utc"] and a["record_sha256"] != b["record_sha256"]
        tampered = dict(a, record_created_at_utc=b["record_created_at_utc"])
        assert not pi.verify_record(tampered)

    def test_missing_creation_time_fails(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows))
        stripped = {k: v for k, v in rec.items() if k != "record_created_at_utc"}
        stripped["record_sha256"] = snaps.content_sha256({k: v for k, v in stripped.items() if k != "record_sha256"})
        assert not pi.verify_record(stripped)                       # v2 without a creation time never verifies
        assert pi.timing_violations(rec["timing"], None, TARGET_TIP) == ["record_created_at_missing"]
        t = dict(rec["timing"], inference_completed_at_utc=None)
        assert "inference_completed_at_utc:missing" in pi.timing_violations(t, rec["record_created_at_utc"], TARGET_TIP)

    def test_record_created_after_tipoff_is_refused(self, wh, rows, frozen):
        at = TARGET_TIP - _dt.timedelta(seconds=2)                  # inference starts before tip, creation lands after
        with pytest.raises(pi.InferenceRefused, match="record_created_not_before_tipoff"):
            _predict(frozen, _history(wh, rows), at=at, clock=_ticking(at, _dt.timedelta(seconds=1)))

    def test_source_after_creation_is_refused(self, wh, rows, frozen):
        at = TARGET_TIP - _dt.timedelta(minutes=85)
        late = _with_sources(_snapshot(), snaps.iso(at + _dt.timedelta(minutes=1)))
        with pytest.raises(pi.InferenceRefused, match="source:schedule:not_before_record_creation"):
            _predict(frozen, _history(wh, rows), snap=late, at=at)
        with pytest.raises(pi.InferenceRefused, match="extra:topup"):
            _predict(frozen, _history(wh, rows), at=at, extra_source_times={"topup": snaps.iso(at + _dt.timedelta(hours=1))})

    def test_clock_that_does_not_advance_fails_closed(self, wh, rows, frozen):
        at = TARGET_TIP - _dt.timedelta(minutes=85)
        with pytest.raises(pi.InferenceRefused, match="inference_completed_at_utc:not_before_record_creation"):
            _predict(frozen, _history(wh, rows), at=at, clock=lambda: at)

    def test_replay_is_never_authentic(self, wh, rows, frozen):
        at = TARGET_TIP + _dt.timedelta(hours=3)
        rec = _predict(frozen, _history(wh, rows), at=at, replay=True)
        assert rec["provenance"]["mode"] == "offline_replay" and rec["provenance"]["authentic_pregame"] is False
        assert "record_created_not_before_tipoff" in rec["timing_violations"] and pi.verify_record(rec)
        # even a replay run before tip-off with clean timing stays non-authentic
        early = _predict(frozen, _history(wh, rows), replay=True)
        assert early["timing_violations"] == [] and early["provenance"]["authentic_pregame"] is False

    def test_legacy_v1_records_still_verify_and_are_not_rewritten(self, wh, rows, frozen, tmp_path):
        rec = _predict(frozen, _history(wh, rows))
        v1 = {k: v for k, v in rec.items() if k not in ("record_created_at_utc", "timing", "timing_violations", "record_sha256")}
        v1["schema_version"] = "pregame-prediction-1"
        v1["record_sha256"] = snaps.content_sha256(v1)
        assert pi.verify_record(v1)
        p = pi.write_record(tmp_path, v1)
        before = p.read_bytes()
        with pytest.raises(pi.DuplicateRecord):                      # same snapshot: v2 record refused, v1 kept
            pi.write_record(tmp_path, rec)
        assert p.read_bytes() == before and not os.access(p, os.W_OK)


# --------------------------------------------------------------------------- Step 8D.3F-B2: frozen 8B baselines in the record


def _pregame_item(hist, i):
    o = i.verdict.observation
    fx = hist.fixtures[o.game_id]
    return pi.assemble(o.athlete_id, o.team_id, o.opponent_team_id, o.game_id, fx.home_team_id, fx.away_team_id,
                       i.sample.start, o.season_type, hist)


def _strip_v3(rec, schema):
    old = {k: v for k, v in rec.items() if k != "record_sha256"}
    old.pop("interval_calibration", None)
    old["players"] = [{k: v for k, v in p.items() if k not in ("baseline_8b", "paired_eligible", "intervals_conditional",
                                                                  "intervals_unconditional")} for p in rec["players"]]
    old["schema_version"] = schema
    old["record_sha256"] = snaps.content_sha256(old)
    return old


class TestBaseline8B:
    def test_reproduces_training_path_and_formulas(self, wh, rows, frozen):
        models, _ = frozen
        hist = _history(wh, rows)
        cfg = pb.Config()
        part = [i for i in rows if pb.eligible(i, "participation")][-60:]
        assert part
        train = pr.participation_8b(models, part, cfg)
        pre = [pi.baseline_8b(models, _pregame_item(hist, i), True, False, False)["predictions"]["participation_probability"]
               for i in part]
        assert np.max(np.abs(np.array(pre) - train)) < 1e-12
        vals = [i for i in rows if pb.eligible(i, "pts")][-60:]
        for i in vals:
            b = pi.baseline_8b(models, _pregame_item(hist, i), False, True, True)["predictions"]["conditional_on_playing"]
            f = i.sample.features
            assert b["minutes_l5_mean"] == f["minutes_l5_mean"] == pr.conditional_8b("minutes", [i])[0]
            assert b["pts_l10_mean"] == f["pts_l10_mean"] == pr.conditional_8b("pts", [i])[0]
            for st in ("reb", "ast"):
                rate = f[f"{st}_l10_mean"] / f["minutes_l10_mean"] if f["minutes_l10_mean"] > 0 else 0.0
                assert b[f"{st}_rate_l10_x_minutes_l5"] == pytest.approx(rate * f["minutes_l5_mean"], abs=1e-12)
                assert b[f"{st}_rate_l10_x_minutes_l5"] == pr.conditional_8b(st, [i])[0]

    def test_same_inputs_and_cutoff_as_lightgbm(self, wh, rows, frozen):
        models, _ = frozen
        hist = _history(wh, rows)
        rec = _predict(frozen, hist)
        s1 = _by(rec)["s1"]
        item = pi.assemble("s1", hist.wh("1"), hist.wh("2"), TARGET, hist.wh("1"), hist.wh("2"), TARGET_TIP, 2, hist)
        assert s1["baseline_8b"]["predictions"] == pi.baseline_8b(models, item, True, True, True)["predictions"]
        assert s1["baseline_8b"]["predictions"]["participation_probability"] == pytest.approx(
            float(models.logistic.predict([pb.logistic_row(item, 1.0)])[0]))
        assert rec["history_usable_until_utc"] == snaps.iso(TARGET_TIP - pf.POSTGAME_LAG)
        assert s1["baseline_8b"]["selection"] == {"participation": "logistic", "minutes": "minutes_l5", "pts": "pts_l10",
                                                  "reb": "reb_rate_l10_x_minutes", "ast": "ast_rate_l10_x_minutes"}
        p = s1["baseline_8b"]["predictions"]
        assert p["availability_adjusted"]["pts_l10_mean_x_p_play"] == pytest.approx(
            p["participation_probability"] * p["conditional_on_playing"]["pts_l10_mean"])
        lg = s1["predictions"]
        assert "minutes_conditional_median_l1" in lg["conditional_on_playing"] and "median" in rec["notes"]["baseline_8b"].lower()
        assert s1["paired_eligible"] == {k: True for k in pi.PAIRED_ENDPOINTS}

    def test_model_hash_and_schema_mismatch_refused(self, frozen, frozen_copy):
        models, _ = frozen
        schemas = {k: json.loads((script.DEFAULT_DIRS[k] / "feature_schema.json").read_text())
                   for k in ("8b", "8c1", "8c2", "8c3")}
        protocol = json.loads(infer_script.PROTOCOL.read_text())
        assert pi.verify_frozen(models, protocol, schemas)["hashes"]["8b/logistic_model.json"] == \
            protocol["frozen_inputs"]["model_files_sha256"]["8b/logistic_model.json"]
        bad = json.loads(json.dumps(protocol))
        bad["frozen_inputs"]["model_files_sha256"]["8b/logistic_model.json"] = "0" * 64
        with pytest.raises(pi.InferenceRefused):
            pi.verify_frozen(models, bad, schemas)
        s2 = json.loads(json.dumps(schemas))
        s2["8b"]["logistic_inputs"] = s2["8b"]["logistic_inputs"][::-1]
        with pytest.raises(pi.InferenceRefused):
            pi.verify_frozen(models, protocol, s2)
        with pytest.raises(pi.InferenceRefused):                         # missing 8B schema fails closed
            pi.verify_frozen(models, protocol, {k: v for k, v in schemas.items() if k != "8b"})
        f = frozen_copy["8b"] / "logistic_model.json"
        doc = json.loads(f.read_text())
        doc["train"]["weights"][0] += 1e-6                                # tampered frozen logistic
        f.write_text(json.dumps(doc))
        with pytest.raises(pi.InferenceRefused):
            pi.verify_frozen(pr.load_models(frozen_copy, require_generated_exports=False), protocol, schemas)

    def test_missing_history_and_stale_team_abstain_for_both(self, wh, rows, frozen):
        g = _by(_predict(frozen, _history(wh, rows)))["ghost"]
        assert g["baseline_8b"]["status"] == "abstained"
        assert "participation_ineligible:insufficient_history" in g["baseline_8b"]["abstention_reasons"]
        assert not any(g["paired_eligible"].values())
        rec = _predict(frozen, _history(wh, rows, drop_rows={"g089"}))
        for p in rec["players"]:
            assert p["baseline_8b"]["status"] == "abstained" and "own_team_history_stale" in p["baseline_8b"]["abstention_reasons"]
        assert rec["counts"]["baseline_8b_predicted"] == 0 and not any(rec["counts"]["paired_eligible"].values())

    def test_window_mean_missing_is_a_baseline_only_abstention(self, wh, rows, frozen):
        models, _ = frozen
        hist = _history(wh, rows)
        item = pi.assemble("s1", hist.wh("1"), hist.wh("2"), TARGET, hist.wh("1"), hist.wh("2"), TARGET_TIP, 2, hist)
        item.sample.features["pts_l10_mean"] = None
        b = pi.baseline_8b(models, item, True, True, True)
        assert "pts_l10_mean" not in b["predictions"]["conditional_on_playing"]
        assert any(r.startswith("8b_pts_feature_missing") for r in b["abstention_reasons"])
        player = {"predictions": {"participation_probability": 0.9, "conditional_on_playing": {
            "minutes_conditional_median_l1": 20.0, "pts_conditional": 9.0, "reb_conditional": 3.0, "ast_conditional": 2.0}},
            "baseline_8b": b}
        assert pi.paired_eligible(player) == {"participation": True, "minutes": True, "pts": False, "reb": True, "ast": True}

    def test_opponent_gate_applies_to_both(self, wh, rows, frozen):
        hist = _history(wh, rows)
        sched2 = [x for x in _schedule() if x["game_id"] != "g089"] + [
            {"game_id": "g_opp", "start": TARGET_TIP - _dt.timedelta(days=1), "state": "post",
             "status_name": "STATUS_FINAL", "season_type": 2, "teams": ["2", "3"]}]
        rec = _predict(frozen, hist, schedules={"1": _schedule(), "2": sched2})
        if rec["freshness"]["2"]["status"] == "usable":
            pytest.skip("synthetic opponent stayed usable")
        checked = [p for p in _by(rec).values() if p["team_id"] == "1" and p["status"] == "predicted"]
        assert checked
        for p in checked:
            assert "pts_l10_mean" not in p["baseline_8b"]["predictions"].get("conditional_on_playing", {})
            assert "pts_conditional" not in p["predictions"]["conditional_on_playing"]
            assert p["paired_eligible"]["pts"] is False and p["paired_eligible"]["participation"] is True

    def test_record_hash_covers_baselines(self, wh, rows, frozen, tmp_path):
        rec = _predict(frozen, _history(wh, rows))
        assert rec["schema_version"] == pi.UNRELEASED_SCHEMA and rec["record_created_at_utc"] and pi.verify_record(rec)
        tampered = json.loads(json.dumps(rec))
        _by(tampered)["s1"]["baseline_8b"]["predictions"]["participation_probability"] = 0.5
        assert not pi.verify_record(tampered)
        p = pi.write_record(tmp_path, rec)
        assert not os.access(p, os.W_OK)
        with pytest.raises(pi.DuplicateRecord):
            pi.write_record(tmp_path, rec)

    def test_v1_and_v2_records_still_verify(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows))
        assert pi.verify_record(_strip_v3(rec, "pregame-prediction-2"))
        v2_no_stamp = _strip_v3({k: v for k, v in rec.items() if k != "record_created_at_utc"}, "pregame-prediction-2")
        assert not pi.verify_record(v2_no_stamp)
        v1 = _strip_v3({k: v for k, v in rec.items() if k not in ("record_created_at_utc", "timing", "timing_violations")},
                       "pregame-prediction-1")
        assert pi.verify_record(v1)

    def test_clean_checkout_without_exports(self, frozen_copy, monkeypatch, wh, rows, frozen):
        reference = _predict(frozen, _history(wh, rows))
        monkeypatch.setattr(script, "DEFAULT_DIRS", frozen_copy)
        assert not list(frozen_copy["8b"].glob("predictions*.csv.gz"))
        clean = _predict(infer_script.frozen_models(), _history(wh, rows))
        assert [p["baseline_8b"] for p in clean["players"]] == [p["baseline_8b"] for p in reference["players"]]


# --------------------------------------------------------------------------- B3: frozen conditional intervals

UNC = infer_script.UNCERTAINTY
PROSP = infer_script.PROSPECTIVE


def _cal_inputs():
    return ((UNC / "intervals.json").read_bytes(), json.loads((PROSP / "protocol.json").read_text()),
            (PROSP / "PROTOCOL_SHA256").read_text(), json.loads((UNC / "artifact_hashes.json").read_text()))


class TestConditionalIntervals:
    def test_formula_offsets_and_provenance(self, wh, rows, frozen):
        _, fz = frozen
        cal = fz["intervals"]
        src = json.loads((UNC / "intervals.json").read_text())["stats"]
        rec = _predict(frozen, _history(wh, rows))
        s1 = _by(rec)["s1"]
        cond = s1["predictions"]["conditional_on_playing"]
        assert cal["artifact_sha256"] == hashlib.sha256((UNC / "intervals.json").read_bytes()).hexdigest()
        assert cal["prospective_protocol_sha256"] == (PROSP / "PROTOCOL_SHA256").read_text().strip()
        assert rec["interval_calibration"]["method"] == pi.INTERVAL_METHOD == "frozen_val_early_abs_conformal"
        for st in pi.INTERVAL_STATS:
            iv = s1["intervals_conditional"][st]
            point = cond[pi.LGBM_NAMES[st]]
            assert iv["status"] == "predicted" and iv["point"] == point
            assert (iv["method"], iv["calibration_version"], iv["artifact_sha256"]) == (
                pi.INTERVAL_METHOD, "step8d2-8d54345b", cal["artifact_sha256"])
            for lvl in pi.INTERVAL_LEVELS:
                q = src[st]["methods"][pi.INTERVAL_METHOD][lvl]["offsets"][1]
                x = iv["levels"][lvl]
                assert x["nominal_coverage"] == float(lvl)
                assert x["lower"] == max(point - q, 0.0) and x["upper"] == max(point + q, 0.0)
            assert pi.intervals_valid(iv)
        assert s1["intervals_unconditional"]["status"] == "unavailable"
        assert "interval" not in json.dumps(s1["predictions"].get("availability_adjusted", {}))

    def test_clipping_and_nesting_rules(self, frozen):
        cal = frozen[1]["intervals"]
        out = pi.conditional_intervals(cal, {"ast_conditional": 0.3, "minutes_conditional_median_l1": 30.0})
        a = out["ast"]["levels"]
        assert all(a[l]["lower"] == 0.0 and a[l]["lower_clipped_at_zero"] for l in pi.INTERVAL_LEVELS)
        assert a["0.5"]["upper"] < a["0.8"]["upper"] < a["0.9"]["upper"]
        m = out["minutes"]["levels"]
        assert m["0.9"]["lower"] < m["0.8"]["lower"] < m["0.5"]["lower"] < 30 < m["0.5"]["upper"]
        bad = {"status": "predicted", "levels": {"0.5": {"lower": 1, "upper": 5}, "0.8": {"lower": 2, "upper": 6},
                                                 "0.9": {"lower": 0, "upper": 7}}}
        assert not pi.intervals_valid(bad)
        assert not pi.intervals_valid({"levels": {l: {"lower": -1, "upper": 1} for l in pi.INTERVAL_LEVELS}})

    def test_artifact_verification(self, tmp_path):
        b, proto, sha, ah = _cal_inputs()
        assert pi.verify_intervals(b, proto, sha, ah)["method"] == pi.INTERVAL_METHOD
        with pytest.raises(pi.InferenceRefused, match="hash_mismatch_protocol"):
            pi.verify_intervals(b + b" ", proto, sha, ah)
        p2 = json.loads(json.dumps(proto))
        p2["frozen_inputs"]["interval_offsets"]["pts"]["0.8"][1] += 0.1
        with pytest.raises(pi.InferenceRefused, match="prospective_protocol_hash_mismatch"):
            pi.verify_intervals(b, p2, sha, ah)
        with pytest.raises(pi.InferenceRefused, match="artifact_hashes"):
            pi.verify_intervals(b, proto, sha, {"sha256": {"intervals.json": "0" * 64}})
        src = json.loads(b)
        src["stats"]["reb"]["methods"][pi.INTERVAL_METHOD]["0.9"]["offsets"] = [-1.0, 1.0]
        with pytest.raises(pi.InferenceRefused, match="not_symmetric_nested"):
            pi.verify_intervals(json.dumps(src).encode(), proto, sha, ah)
        for missing in ("intervals.json", "artifact_hashes.json"):
            d = tmp_path / missing
            d.mkdir()
            for f in ("intervals.json", "artifact_hashes.json"):
                if f != missing:
                    (d / f).write_bytes((UNC / f).read_bytes())
            with pytest.raises(pi.InferenceRefused, match="artifact missing"):
                infer_script.interval_calibration(PROSP, d)

    def test_missing_calibration_abstains_explicitly(self, wh, rows, frozen):
        models, fz = frozen
        no_cal = {k: v for k, v in fz.items() if k != "intervals"}
        rec = _predict((models, no_cal), _history(wh, rows))
        assert pi.verify_record(rec) and rec["interval_calibration"] == {"status": "unavailable"}
        for p in rec["players"]:
            assert all(v == {"status": "abstained", "abstention_reason": "interval_calibration_unavailable"}
                       for v in p["intervals_conditional"].values())
        partial = json.loads(json.dumps(fz["intervals"]))
        del partial["offsets"]["reb"]
        out = pi.conditional_intervals(partial, {"reb_conditional": 5.0, "pts_conditional": 10.0})
        assert out["reb"]["abstention_reason"] == "interval_calibration_missing_for_stat"
        assert out["pts"]["status"] == "predicted"

    def test_no_conditional_prediction_abstains(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows))
        ghost = _by(rec)["ghost"]
        assert ghost["status"] == "abstained"
        assert all(v["abstention_reason"] == "no_conditional_prediction" for v in ghost["intervals_conditional"].values())
        out = pi.conditional_intervals(frozen[1]["intervals"], {"minutes_conditional_median_l1": 20.0})
        assert out["minutes"]["status"] == "predicted"
        assert {out[s]["abstention_reason"] for s in ("pts", "reb", "ast")} == {"no_conditional_prediction"}
        assert rec["counts"]["intervals_predicted"] == {
            st: sum(p["intervals_conditional"][st]["status"] == "predicted" for p in rec["players"]) for st in pi.INTERVAL_STATS}

    def test_intervals_computed_before_completion_and_creation(self, wh, rows, frozen, monkeypatch):
        reads = []
        at = TARGET_TIP - _dt.timedelta(minutes=85)
        tick = _ticking(at)

        def clock():
            reads.append("clock")
            return tick()
        orig = pi.conditional_intervals
        monkeypatch.setattr(pi, "conditional_intervals", lambda *a: reads.append("interval") or orig(*a))
        rec = _predict(frozen, _history(wh, rows), clock=clock)
        assert reads.count("clock") == 2 and reads[-2:] == ["clock", "clock"] and "clock" not in reads[:-2]
        assert rec["timing_violations"] == [] and rec["provenance"]["authentic_pregame"]

    def test_replay_labelled_and_record_integrity(self, wh, rows, frozen, tmp_path):
        hist = _history(wh, rows)
        late = TARGET_TIP + _dt.timedelta(hours=2)
        rep = _predict(frozen, hist, at=late, replay=True)
        assert rep["provenance"]["mode"] == "offline_replay" and rep["provenance"]["authentic_pregame"] is False
        assert _by(rep)["s1"]["intervals_conditional"]["pts"]["status"] == "predicted" and pi.verify_record(rep)
        rec = _predict(frozen, hist)
        again = _predict(frozen, hist)
        assert [p["intervals_conditional"] for p in rec["players"]] == [p["intervals_conditional"] for p in again["players"]]
        t = json.loads(json.dumps(rec))
        _by(t)["s1"]["intervals_conditional"]["pts"]["levels"]["0.8"]["upper"] += 1
        assert not pi.verify_record(t)
        p = pi.write_record(tmp_path, rec)
        assert not os.access(p, os.W_OK)
        with pytest.raises(pi.DuplicateRecord):
            pi.write_record(tmp_path, rec)

    def test_v1_v2_v3_still_verify(self, wh, rows, frozen):
        rec = _predict(frozen, _history(wh, rows))
        assert rec["schema_version"] == "pregame-prediction-4"
        v3 = {k: v for k, v in rec.items() if k not in ("record_sha256", "interval_calibration")}
        v3["players"] = [{k: v for k, v in p.items() if not k.startswith("intervals_")} for p in rec["players"]]
        v3["schema_version"] = "pregame-prediction-3"
        v3["record_sha256"] = snaps.content_sha256(v3)
        assert pi.verify_record(v3)
        assert pi.verify_record(_strip_v3(rec, "pregame-prediction-2"))
        assert not pi.verify_record(_strip_v3({k: v for k, v in rec.items() if k != "record_created_at_utc"},
                                              "pregame-prediction-4"))


# --------------------------------------------------------------------------- B4.3: warehouse release provenance (v5)
# Offline fixture only: the "release" is the synthetic top_base packaged locally and served by a fake
# transport whose publication metadata is set by the test. No real release is read or published.

from backend.services.research import warehouse_release as wrel  # noqa: E402
from backend.tests.test_warehouse_release import FakeTransport  # noqa: E402

REL_GEN = _dt.datetime(2026, 1, 13, 9, 30, tzinfo=_dt.timezone.utc)


def _package(base, out, gen=REL_GEN, parent=None):
    return wrel.package(base, out, role="prospective_base", generated_at=gen, parent_release=parent,
                        source={"builder": "offline_fixture", "workflow_run_id": None, "commit": None,
                                "production_asset_digest": None},
                        validation={"status": "pass", "fixture": "offline_test_only",
                                    "quarantined_games": [], "unreconciled_games": []})


def _snap_window(tmp, window):
    s = _top_snapshot()
    s["window"] = window
    s["captured_at_utc"] = snaps.iso(TOP_TIP - _dt.timedelta(minutes=90 if window == "T-90" else 30))
    s.pop("snapshot_sha256")
    s["snapshot_sha256"] = snaps.content_sha256(s)
    p = tmp / f"snap-{window}.json"
    p.write_text(json.dumps(s))
    return p


@pytest.fixture()
def rel_env(top_base, tmp_path, frozen, monkeypatch):
    # fixture base ends 2026-01-12; the back-to-back game is topped up, so allow 48 h here only
    monkeypatch.setattr(wrel, "MAX_STALENESS", _dt.timedelta(hours=72))
    pkg = _package(top_base, tmp_path / "pkgA")
    t = FakeTransport()
    t.add(pkg)
    v_ = _top_validator(top_base)

    def run(window="T-90", *, store="store", minutes=85, transport=t, replay=False, **src):
        at = TOP_TIP - _dt.timedelta(minutes=minutes)
        res = wrel.Resolver(transport, tmp_path / "cache", clock=lambda: at)
        return e2e.run_pipeline_release(_snap_window(tmp_path, window), tmp_path / store, res,
                                        tmp_path / f"work-{store}-{window}", _e2e_sources(**src),
                                        clock=_ticking(at, _dt.timedelta(milliseconds=1)), replay=replay,
                                        validator=v_, manifest=v_.manifest, specs=[], frozen=frozen)
    return {"run": run, "t": t, "pkg": pkg, "tmp": tmp_path, "base": top_base}


def _record(env, r, store="store"):
    return json.loads((env["tmp"] / store / r["prediction_record"]).read_text())


class TestWarehouseReleaseProvenance:
    def test_v5_record_carries_sealed_verified_chain(self, rel_env):
        before = wt.sha256_file(rel_env["base"])
        r = rel_env["run"]()
        assert r["status"] == "ok", r
        rec = _record(rel_env, r)
        w = rec["warehouse_release"]
        assert rec["schema_version"] == "pregame-prediction-5" and pi.verify_record(rec)
        assert rec["provenance"]["authentic_pregame"] is True and rec["timing_violations"] == []
        assert w["base"]["release_tag"] == rel_env["pkg"]["tag"] == r["warehouse_release_tag"]
        assert w["base"]["sqlite_sha256"] == before == w["topup"]["base_sqlite_sha256"]
        assert w["final_sqlite_sha256"] == w["topup"]["final_sqlite_sha256"] == rec["runtime"]["warehouse_sha256"]
        assert w["final_sqlite_sha256"] != before and w["topup"]["added_games"] == [TOP_GID]
        assert w["topup"]["record_verifies"] and w["window_pin"]["reason"] == "primary_window_selects_newest"
        assert w["base"]["publication"]["available_at_utc"] == "2026-01-13T09:35:00Z"
        assert w["base"]["generated_at_utc"] == "2026-01-13T09:30:00Z"
        assert rec["timing"]["warehouse_release"]["available_at_utc"] == "2026-01-13T09:35:00Z"
        assert snaps.parse_time(rec["timing"]["warehouse_release"]["available_at_utc"]) < snaps.parse_time(
            rec["record_created_at_utc"]) < TOP_TIP
        assert wt.sha256_file(rel_env["base"]) == before
        cached = rel_env["tmp"] / "cache" / before / "warehouse.sqlite"
        assert wt.sha256_file(cached) == before and not os.access(cached, os.W_OK)

    def test_missing_publication_evidence_or_mutable_release_refused(self, rel_env):
        tag = rel_env["pkg"]["tag"]
        rel_env["t"].releases[tag]["published_at"] = None
        r = rel_env["run"]()
        assert (r["status"], r["reason"]) == ("warehouse_release_refused", "publication_evidence_missing")
        rel_env["t"].add(rel_env["pkg"], immutable=False)
        r = rel_env["run"]()
        assert (r["status"], r["reason"]) == ("warehouse_release_refused", "release_not_immutable")
        assert not (rel_env["tmp"] / "store" / "predictions").exists()

    def test_generated_at_is_not_publication(self, rel_env):
        # generated well before use, but only readable AFTER the inference time: refused
        rel_env["t"].add(rel_env["pkg"], published_at="2026-01-13T23:00:00Z")
        r = rel_env["run"]()
        assert (r["status"], r["reason"]) == ("warehouse_release_refused", "release_not_available_before_use")
        v = pi.timing_violations({"snapshot_captured_at_utc": "2026-01-13T22:30:00Z",
                                  "feature_cutoff_utc": "2026-01-13T20:00:00Z",
                                  "inference_started_at_utc": "2026-01-13T22:35:00Z",
                                  "inference_completed_at_utc": "2026-01-13T22:35:01Z",
                                  "warehouse_release": {"generated_at_utc": "2026-01-13T09:30:00Z",
                                                        "available_at_utc": "2026-01-13T22:40:00Z"}},
                                 "2026-01-13T22:35:02Z", TOP_TIP)
        assert v == ["warehouse_release.available_at_utc:not_before_record_creation"]
        v = pi.timing_violations({"snapshot_captured_at_utc": "2026-01-13T22:30:00Z",
                                  "feature_cutoff_utc": "2026-01-13T20:00:00Z",
                                  "inference_started_at_utc": "2026-01-13T22:35:00Z",
                                  "inference_completed_at_utc": "2026-01-13T22:35:01Z",
                                  "warehouse_release": {"generated_at_utc": "2026-01-13T09:30:00Z",
                                                        "available_at_utc": None}},
                                 "2026-01-13T22:35:02Z", TOP_TIP)
        assert v == ["warehouse_release.available_at_utc:missing"]

    def test_corrupt_release_and_no_fallback(self, rel_env, top_base):
        alt = rel_env["tmp"] / "alt.sqlite"
        shutil.copyfile(top_base, alt)
        c = sqlite3.connect(alt)
        c.execute("UPDATE games SET fetched_at = '2026-01-20T00:00:01+00:00' WHERE game_id = 'g000'")
        c.commit()
        c.close()
        pkg_b = _package(alt, rel_env["tmp"] / "pkgB", gen=REL_GEN + _dt.timedelta(hours=1), parent=rel_env["pkg"]["tag"])
        rel_env["t"].add(pkg_b)
        rel_env["t"].blobs[(pkg_b["tag"], wrel.DB_ASSET)] = gzip.compress(b"tampered")
        r = rel_env["run"]()
        assert (r["status"], r["reason"], r["halt"]) == ("warehouse_release_refused", "gzip_sha_mismatch", True)
        assert not (rel_env["tmp"] / "store" / "predictions").exists()       # the valid older release is NOT used

    def test_record_and_block_tampering(self, rel_env):
        r = rel_env["run"]()
        rec = _record(rel_env, r)
        t = json.loads(json.dumps(rec))
        t["warehouse_release"]["base"]["release_tag"] = "research-warehouse-20260113T0930Z-aaaaaaaaaaaa"
        assert not pi.verify_record(t)
        resealed = dict(t)
        resealed["record_sha256"] = snaps.content_sha256({k: v for k, v in t.items() if k != "record_sha256"})
        assert not pi.verify_record(resealed)                    # inner provenance seal still broken
        stripped = {k: v for k, v in rec.items() if k not in ("warehouse_release", "record_sha256")}
        stripped["record_sha256"] = snaps.content_sha256(stripped)
        assert not pi.verify_record(stripped)                    # v5 without its block
        v4_with_block = {**{k: v for k, v in rec.items() if k != "record_sha256"}, "schema_version": "pregame-prediction-4"}
        v4_with_block["record_sha256"] = snaps.content_sha256(v4_with_block)
        assert not pi.verify_record(v4_with_block)               # no legacy record may carry a block

    def test_t30_reuses_t90_release_and_records_its_own_topup(self, rel_env, top_base):
        a = rel_env["run"]("T-90")
        assert a["status"] == "ok"
        alt = rel_env["tmp"] / "alt2.sqlite"
        shutil.copyfile(top_base, alt)
        c = sqlite3.connect(alt)
        c.execute("UPDATE games SET fetched_at = '2026-01-20T00:00:02+00:00' WHERE game_id = 'g001'")
        c.commit()
        c.close()
        rel_env["t"].add(_package(alt, rel_env["tmp"] / "pkgC", gen=REL_GEN + _dt.timedelta(hours=2)))
        b = rel_env["run"]("T-30", minutes=25)
        assert b["status"] == "ok", b
        ra, rb = _record(rel_env, a), _record(rel_env, b)
        assert rb["warehouse_release"]["base"]["release_tag"] == ra["warehouse_release"]["base"]["release_tag"]
        assert rb["warehouse_release"]["window_pin"]["pinned_release_tag"] == rel_env["pkg"]["tag"]
        assert rb["warehouse_release"]["window_pin"]["reason"] == "reuses_t90_base_release"
        assert rb["warehouse_release"]["topup"]["record_sha256"]                    # its own top-up, recorded
        assert pi.verify_record(rb) and rb["provenance"]["authentic_pregame"]
        fresh = rel_env["run"]("T-30", store="other", minutes=25)                   # no T−90 record in this store
        assert _record(rel_env, fresh, "other")["warehouse_release"]["window_pin"]["reason"] == "no_t90_record"
        assert fresh["warehouse_release_tag"] != rel_env["pkg"]["tag"]

    def test_t30_fails_closed_on_unverifiable_t90(self, rel_env, e2e_env):
        run_v4, tmp = e2e_env
        assert run_v4("store")["status"] == "ok"                  # a v4 (release-less) T−90 record in this store
        r = rel_env["run"]("T-30", minutes=25)
        assert (r["status"], r["reason"]) == ("warehouse_release_refused", "t90_record_not_verified_v5")

    def test_topup_provenance_rules(self, rel_env):
        r = rel_env["run"]()
        rec = _record(rel_env, r)
        good = rec["warehouse_release"]
        cutoff, usable = TOP_TIP, TOP_TIP - _dt.timedelta(hours=4)
        rt_ = {"warehouse_sha256": good["final_sqlite_sha256"]}
        assert pi.warehouse_release_errors(good, rt_, cutoff, usable) == []

        def mutate(fn):
            b = json.loads(json.dumps(good))
            fn(b)
            b["provenance_sha256"] = snaps.content_sha256({k: v for k, v in b.items() if k != "provenance_sha256"})
            return pi.warehouse_release_errors(b, rt_, cutoff, usable)
        assert "provenance_seal" in pi.warehouse_release_errors({**good, "final_sqlite_sha256": "x"}, rt_, cutoff, usable)
        assert mutate(lambda b: b["topup"]["quarantined"].append({"game_id": TOP_GID})) == \
            [f"topup_added_unresolved_game:{TOP_GID}"]
        assert mutate(lambda b: b["topup"]["sources"][TOP_GID]["summary"].update(retrieved_at=None)) == \
            [f"topup_source_provenance_missing:{TOP_GID}.summary"]
        assert mutate(lambda b: b["topup"]["plan_states"].update({TOP_GID: "present"})) == \
            [f"topup_added_unplanned_game:{TOP_GID}"]
        assert mutate(lambda b: b["topup"].update(feature_cutoff_utc="2026-01-14T01:00:00Z")) == ["topup_cutoff_mismatch"]
        assert mutate(lambda b: b["topup"].update(record_verifies=False)) == ["topup_record_hash"]
        assert "final_warehouse_sha_chain" in mutate(lambda b: b.update(final_sqlite_sha256="0" * 64))
        assert "base_reference_seal" in mutate(lambda b: b["base"].update(unreconciled_games=["g5"]))
        assert "window_pin_mismatch" in mutate(lambda b: b["window_pin"].update(pinned_release_tag="other"))
        assert pi.warehouse_release_errors(good, {"warehouse_sha256": "local-unverified"}, cutoff, usable) == \
            ["final_warehouse_sha_chain"]

    def test_unreconciled_base_and_frozen_base_refused(self, rel_env):
        r = rel_env["run"]()
        good = _record(rel_env, r)["warehouse_release"]
        base = {k: v for k, v in good["base"].items() if k != "reference_sha256"}
        for patch, err in (({"unreconciled_games": ["g 5; x"]}, "base_unreconciled_list_invalid"),
                           ({"unreconciled_games": None}, "base_unreconciled_list_invalid"),
                           ({"sqlite_sha256": wrel.FROZEN_SQLITE_SHA256}, "frozen_warehouse_used_as_base"),
                           ({"role": "frozen_modeling"}, "base_not_a_prospective_release")):
            b = {**base, **patch}
            b["reference_sha256"] = wrel.sha256_bytes(wrel.canonical(b).encode())
            blk = {**good, "base": b}
            blk = {k: v for k, v in blk.items() if k != "provenance_sha256"}
            blk["provenance_sha256"] = snaps.content_sha256(blk)
            assert err in pi.warehouse_release_errors(blk, {"warehouse_sha256": good["final_sqlite_sha256"]},
                                                      TOP_TIP, TOP_TIP - _dt.timedelta(hours=4))

    def test_v4_path_unchanged_and_legacy_records_read(self, e2e_env):
        run, tmp = e2e_env
        r = run()
        rec = json.loads((tmp / "store" / r["prediction_record"]).read_text())
        assert rec["schema_version"] == "pregame-prediction-4" and "warehouse_release" not in rec
        assert pi.verify_record(rec) and "warehouse_release" not in rec["timing"]
        for old in ("pregame-prediction-1", "pregame-prediction-2", "pregame-prediction-3"):
            x = {k: v for k, v in rec.items() if k != "record_sha256"}
            x["schema_version"] = old
            x["record_sha256"] = snaps.content_sha256(x)
            assert pi.verify_record(x)


# --------------------------------------------------------------------------- 8D.3B task 2: release CLI
# Synthetic only: recorded sources are the offline fixture payloads, the GitHub API is a fake `gh api`
# runner (FakeGitHubAPI), the clock is fixed. Nothing reaches GitHub or ESPN.

from backend.tests.test_warehouse_release import FakeGitHubAPI  # noqa: E402


def _write_fixtures(d, *, sched_at="2026-01-13T22:00:00Z"):
    d.mkdir(parents=True)
    e, s = _top_payloads()
    for t, games in _top_sched().items():
        (d / f"schedule_{t}.json").write_text(json.dumps({"retrieved_at": sched_at, "payload": _raw_schedule(games)}))
    (d / f"event_{TOP_GID}.json").write_text(json.dumps({"retrieved_at": "2026-01-13T22:00:01Z", "payload": e}))
    (d / f"summary_{TOP_GID}.json").write_text(json.dumps({"retrieved_at": "2026-01-13T22:00:05Z", "payload": s}))
    return d


@pytest.fixture()
def cli_env(top_base, tmp_path, frozen, monkeypatch):
    monkeypatch.setattr(wrel, "MAX_STALENESS", _dt.timedelta(hours=72))
    api = FakeGitHubAPI()
    pkg = _package(top_base, tmp_path / "pkg")
    api.add(pkg)
    v_ = _top_validator(top_base)
    fixtures = _write_fixtures(tmp_path / "fixtures")
    snap = json.loads(_snap_window(tmp_path, "T-90").read_text())

    def run(*extra, window="T-90", minutes=85, game=None, tipoff=None, store="store", transport="api", out=None):
        at = TOP_TIP - _dt.timedelta(minutes=minutes)
        snap_path = _snap_window(tmp_path, window)
        argv = ["--snapshot", str(snap_path), "--fixtures", str(fixtures), "--store", str(tmp_path / store),
                "--work", str(tmp_path / f"work-{store}-{window}-{minutes}"), "--cache", str(tmp_path / "cache"),
                "--repo", "o/r", "--game-id", game or snap["game"]["game_id"],
                "--tipoff", tipoff or snap["game"]["scheduled_tipoff_utc"], "--window", window, *extra]
        if out:
            argv += ["--github-output", str(out)]
        t = wrel.GitHubTransport("o/r", runner=api) if transport == "api" else transport
        return e2e.release_main(argv, transport=t, clock=_ticking(at, _dt.timedelta(milliseconds=1)),
                                validator=v_, manifest=v_.manifest, specs=[], frozen=frozen)
    return {"run": run, "api": api, "pkg": pkg, "tmp": tmp_path, "snap": snap}


def _summary(capsys):
    return json.loads(capsys.readouterr().out)


class TestReleaseCli:
    def test_writes_a_verified_v5_record_and_reports_it(self, cli_env, capsys):
        out = cli_env["tmp"] / "gh_output"
        assert cli_env["run"](out=out) == e2e.EXIT_OK
        s = _summary(capsys)
        assert s["status"] == "ok" and s["exit_code"] == 0 and s["warehouse_release_tag"] == cli_env["pkg"]["tag"]
        rec = json.loads((cli_env["tmp"] / "store" / s["prediction_record"]).read_text())
        assert rec["schema_version"] == "pregame-prediction-5" and pi.verify_record(rec)
        assert rec["provenance"]["authentic_pregame"] is True and rec["timing_violations"] == []
        assert snaps.parse_time(rec["record_created_at_utc"]) < TOP_TIP
        assert rec["warehouse_release"]["base"]["publication"]["asset_ids"]
        predicted = [p for p in rec["players"] if p.get("status") == "predicted"]
        assert predicted
        p = predicted[0]
        assert {"athlete_id", "team_id"} <= set(p) and rec["game"]["game_id"] == cli_env["snap"]["game"]["game_id"]
        assert "participation_probability" in p["predictions"]
        assert any(k in rec for k in ("frozen_inputs", "frozen", "models")) or rec.get("runtime")
        assert "status=ok\nexit_code=0\nrecord=" in out.read_text()
        assert all(c[:3] == ["api", "--method", "GET"] for c in cli_env["api"].calls)   # read-only GitHub

    def test_same_window_twice_is_a_duplicate_never_an_overwrite(self, cli_env, capsys):
        assert cli_env["run"]() == e2e.EXIT_OK
        first = _summary(capsys)
        path = cli_env["tmp"] / "store" / first["prediction_record"]
        before = path.read_bytes()
        assert cli_env["run"](minutes=80) == e2e.EXIT_DUPLICATE
        assert _summary(capsys)["status"] == "duplicate_prediction_skipped"
        assert path.read_bytes() == before and not os.access(path, os.W_OK)

    @pytest.mark.parametrize("kw,reason", [
        ({"game": "999"}, "snapshot_mismatch:game_id"),
        ({"tipoff": "2026-01-14T03:00:00Z"}, "snapshot_mismatch:tipoff"),
        ({"tipoff": "tonight"}, "tipoff_unparseable"),
        ({"window": "T-30", "game": None}, None),
    ])
    def test_request_must_match_the_verified_snapshot(self, cli_env, capsys, kw, reason):
        if reason is None:                    # a T-30 request against the T-90 snapshot file
            snap = cli_env["tmp"] / "snap-T-90.json"
            _snap_window(cli_env["tmp"], "T-90")
            argv = ["--snapshot", str(snap), "--fixtures", str(cli_env["tmp"] / "fixtures"), "--store",
                    str(cli_env["tmp"] / "s"), "--work", str(cli_env["tmp"] / "w"), "--cache", str(cli_env["tmp"] / "c"),
                    "--repo", "o/r", "--game-id", cli_env["snap"]["game"]["game_id"],
                    "--tipoff", cli_env["snap"]["game"]["scheduled_tipoff_utc"], "--window", "T-30"]
            assert e2e.release_main(argv, transport=object()) == e2e.EXIT_REFUSED
            assert _summary(capsys)["reason"] == "snapshot_mismatch:window"
            return
        assert cli_env["run"](**kw) == e2e.EXIT_REFUSED
        s = _summary(capsys)
        assert (s["status"], s["reason"]) == ("request_refused", reason)
        assert cli_env["api"].calls == [] and not (cli_env["tmp"] / "store").exists()

    def test_malformed_arguments_are_usage_errors(self, cli_env, capsys):
        with pytest.raises(SystemExit) as e:
            e2e.release_main(["--snapshot", "x"])
        assert e.value.code == 2
        with pytest.raises(SystemExit) as e:
            cli_env["run"](window="T-60")
        assert e.value.code == 2
        with pytest.raises(SystemExit) as e:
            e2e.release_main(["--snapshot", "s", "--fixtures", "f", "--store", "st", "--work", "w", "--cache", "c",
                              "--repo", "bad repo", "--game-id", "1", "--tipoff", "2026-01-14T00:30:00Z",
                              "--window", "T-90"])
        assert e.value.code == 2

    def test_unreadable_or_tampered_snapshot_refused(self, cli_env, capsys):
        bad = cli_env["tmp"] / "bad.json"
        bad.write_text("{not json")
        argv = ["--snapshot", str(bad), "--fixtures", str(cli_env["tmp"] / "fixtures"), "--store", str(cli_env["tmp"] / "s"),
                "--work", str(cli_env["tmp"] / "w"), "--cache", str(cli_env["tmp"] / "c"), "--repo", "o/r",
                "--game-id", "1", "--tipoff", "2026-01-14T00:30:00Z", "--window", "T-90"]
        assert e2e.release_main(argv, transport=object()) == e2e.EXIT_REFUSED
        assert _summary(capsys)["reason"].startswith("snapshot_unreadable")
        s = dict(cli_env["snap"], window="T-90")
        s["game"] = dict(s["game"], game_id="tampered")                    # hash no longer matches
        bad.write_text(json.dumps(s))
        assert e2e.release_main(argv, transport=object()) == e2e.EXIT_REFUSED
        assert _summary(capsys)["reason"] == "snapshot_invalid"

    @pytest.mark.parametrize("mutate,reason,code", [
        (lambda rel: rel.update(immutable=False), "release_not_immutable", e2e.EXIT_REFUSED),
        (lambda rel: rel["assets"][0].update(digest=None), "asset_digest_missing", e2e.EXIT_REFUSED),
        (lambda rel: rel.update(published_at="2026-01-14T00:00:00Z"), "release_not_available_before_use", e2e.EXIT_REFUSED),
        (lambda rel: rel["assets"][0].update(digest="sha256:" + "0" * 64), "asset_digest_mismatch", e2e.EXIT_HALT),
        (lambda rel: rel.update(tag_name="warehouse-latest"), "no_prospective_release_before_tipoff", e2e.EXIT_REFUSED),
    ])
    def test_invalid_releases_fail_closed(self, cli_env, capsys, mutate, reason, code):
        mutate(cli_env["api"].releases[0])
        assert cli_env["run"]() == code
        s = _summary(capsys)
        assert (s["status"], s["reason"]) == ("warehouse_release_refused", reason)
        assert not (cli_env["tmp"] / "store" / "predictions").exists()

    def test_corrupted_download_halts(self, cli_env, capsys):
        rel = cli_env["api"].releases[0]
        b = bytearray(cli_env["api"].blobs[rel["assets"][0]["id"]])
        b[20] ^= 0xFF
        cli_env["api"].blobs[rel["assets"][0]["id"]] = bytes(b)
        assert cli_env["run"]() == e2e.EXIT_HALT
        s = _summary(capsys)
        assert (s["reason"], s["halt"]) == ("gzip_sha_mismatch", True)

    def test_github_unreachable_fails_closed(self, cli_env, capsys):
        def down(args):
            raise wrel.TransportError("gh api failed (1): HTTP 503")
        assert cli_env["run"](transport=wrel.GitHubTransport("o/r", runner=down)) == e2e.EXIT_REFUSED
        assert _summary(capsys)["reason"] == "release_list_unavailable"

    def test_at_or_after_tipoff_nothing_is_written(self, cli_env, capsys):
        assert cli_env["run"](minutes=0) != e2e.EXIT_OK
        s = _summary(capsys)
        assert s["status"] in ("post_tipoff_refused", "warehouse_release_refused")
        assert not (cli_env["tmp"] / "store" / "predictions").exists()

    def test_source_retrieved_after_tipoff_refused(self, cli_env, capsys):
        f = cli_env["tmp"] / "fixtures" / f"summary_{TOP_GID}.json"
        x = json.loads(f.read_text())
        x["retrieved_at"] = snaps.iso(TOP_TIP + _dt.timedelta(minutes=1))
        f.write_text(json.dumps(x))
        assert cli_env["run"]() == e2e.EXIT_REFUSED
        assert _summary(capsys)["status"] == "source_after_tipoff_refused"
        assert not (cli_env["tmp"] / "store" / "predictions").exists()

    def test_mismatched_frozen_models_refuse_before_inference(self, cli_env, capsys, monkeypatch):
        def broken():
            raise pi.InferenceRefused("frozen model hash mismatch")
        monkeypatch.setattr(pi, "predict_game", lambda *a, **k: broken())
        assert cli_env["run"]() == e2e.EXIT_REFUSED
        assert _summary(capsys)["status"] == "inference_refused"
        assert not (cli_env["tmp"] / "store" / "predictions").exists()

    def test_existing_run_and_capture_cli_unchanged(self):
        with pytest.raises(SystemExit) as e:
            e2e.main(["run", "--snapshot", "s"])                 # still requires --base/--fixtures
        assert e.value.code == 2


# --------------------------------------------------------------------------- 8D.3B task 5B: the whole cycle, synthetic
# One store, a controllable clock, the synthetic warehouse packaged as a dated release behind a fake
# `gh api`, the collector's own fake ESPN sources, a fake scoreboard and a synthetic final summary.

from backend.scripts import research_prospective_cycle as cyc  # noqa: E402
from backend.scripts import research_eligible_games as egl  # noqa: E402
from backend.services.research import pregame_collection_ops as pco  # noqa: E402

CYC_FREEZE = _dt.datetime(2026, 1, 10, tzinfo=_dt.timezone.utc)


class _Clock:
    def __init__(self, t):
        self.t, self.n = t, 0

    def set(self, t):
        self.t, self.n = t, 0

    def __call__(self):
        self.n += 1
        return self.t + _dt.timedelta(milliseconds=self.n)


def _board(gid, tip, state="pre", name="STATUS_SCHEDULED"):
    return {"id": gid, "season": {"type": 2}, "status": {"type": {"state": state, "name": name, "completed": state == "post"}},
            "competitions": [{"date": tip.strftime("%Y-%m-%dT%H:%MZ"), "competitors": [
                {"homeAway": "home", "team": {"id": "1"}}, {"homeAway": "away", "team": {"id": "2"}}]}]}


def _final_summary(end):
    _, s = _top_payloads()
    s = json.loads(json.dumps(s))
    s["header"]["id"] = TARGET
    s["header"]["competitions"][0]["date"] = TOP_TIP.strftime("%Y-%m-%dT%H:%MZ")
    s["plays"] = [{"wallclock": snaps.iso(TOP_TIP + _dt.timedelta(minutes=5))}, {"wallclock": snaps.iso(end)}]
    return s


@pytest.fixture()
def cycle_env(top_base, tmp_path, frozen, monkeypatch):
    monkeypatch.setattr(wrel, "MAX_STALENESS", _dt.timedelta(hours=72))
    clock = _Clock(TOP_TIP - _dt.timedelta(hours=3))
    api = FakeGitHubAPI()
    pkg = _package(top_base, tmp_path / "pkg")
    v_ = _top_validator(top_base)
    board = {"day": [_board(TARGET, TOP_TIP)], "down": set()}

    def scoreboard(d):
        if d in board["down"]:
            raise ConnectionError("ESPN 503")
        return {"events": list(board["day"]) if d == TOP_TIP.astimezone(egl.EASTERN).strftime("%Y%m%d") else []}

    end = TOP_TIP + _dt.timedelta(hours=2, minutes=20)
    deps = cyc.Deps(clock=clock, scoreboard=scoreboard,
                    snapshot_sources=pco.fake_sources([(TARGET, "1", "2", TOP_TIP)], clock),
                    capture=lambda snap, base, fx: _write_fixtures(fx),
                    transport=wrel.GitHubTransport("o/r", runner=api),
                    outcome_fetch=lambda gid: wt.Fetched(_final_summary(end), snaps.iso(clock())),
                    pipeline_kw={"validator": v_, "manifest": v_.manifest, "specs": [], "frozen": frozen})
    n = {"k": 0}

    def run(at, store="store"):
        clock.set(at)
        n["k"] += 1
        return cyc.cycle(tmp_path / store, tmp_path / f"tmp-{store}", CYC_FREEZE, deps, f"r{n['k']}")
    return {"run": run, "api": api, "pkg": pkg, "board": board, "tmp": tmp_path, "clock": clock}


def _files(env, kind, store="store"):
    return sorted((env["tmp"] / store / kind).rglob("*.json"))


class TestProspectiveCycle:
    def test_full_sequence_capture_infer_outcome_status(self, cycle_env):
        e = cycle_env
        e["api"].add(e["pkg"])
        a = e["run"](TOP_TIP - _dt.timedelta(minutes=95))                    # T-90 due
        assert a["snapshots"]["captured"] == 1 and a["inference"][0]["status"] == "ok", a
        assert a["inference"][0]["warehouse_release_tag"] == e["pkg"]["tag"]
        b = e["run"](TOP_TIP - _dt.timedelta(minutes=35))                    # T-30 due, pinned to T-90's release
        assert [i["window"] for i in b["inference"]] == ["T-30"] and b["inference"][0]["status"] == "ok"
        recs = _files(e, "predictions")
        assert len(recs) == 2 and all(pi.verify_record(json.loads(f.read_text())) for f in recs)
        before = {f: f.read_bytes() for f in recs}
        dup = e["run"](TOP_TIP - _dt.timedelta(minutes=33))                  # duplicate job run
        assert dup["snapshots"]["captured"] == 0 and dup["inference"] == [] and dup["exit_code"] == cyc.EXIT_OK
        e["board"]["day"] = [_board(TARGET, TOP_TIP, "post", "STATUS_FINAL")]
        early = e["run"](TOP_TIP + _dt.timedelta(hours=4))                   # final, but inside 24 h
        assert early["outcomes"] == [] and not _files(e, "outcomes")
        late = e["run"](TOP_TIP + _dt.timedelta(hours=27))
        assert late["outcomes"][0]["status"] == "ok" and len(_files(e, "outcomes")) == 1
        assert {f: f.read_bytes() for f in recs} == before                   # predictions never touched
        st = late["status"]
        assert st["eligible_games"] == 1 and st["captured_primary_windows"] == 1 and st["capture_rate"] == 1.0
        text = json.dumps([json.loads(f.read_text()) for f in _files(e, "status") + _files(e, "ops")]).lower()
        for word in ("rmse", "log_loss", "decile", "brier", "auc", "verdict", "coverage\": 0"):
            assert word not in text

    def test_missing_or_mutable_release_never_predicts_and_retries_while_pregame(self, cycle_env):
        e = cycle_env
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=95))                    # no release published
        assert r["inference"][0]["status"] == "warehouse_release_refused" and r["exit_code"] == cyc.EXIT_DEGRADED
        e["api"].add(e["pkg"], immutable=False)
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=94))
        assert r["inference"][0]["reason"] == "release_not_immutable" and not _files(e, "predictions")
        e["api"].releases[0]["immutable"] = True
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=93))
        assert r["inference"][0]["status"] == "ok" and len(_files(e, "predictions")) == 1

    def test_tampered_release_halts(self, cycle_env):
        e = cycle_env
        rel = e["api"].add(e["pkg"])
        b = bytearray(e["api"].blobs[rel["assets"][0]["id"]])
        b[20] ^= 0xFF
        e["api"].blobs[rel["assets"][0]["id"]] = bytes(b)
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=95))
        assert r["exit_code"] == cyc.EXIT_HALT and r["halt"] and not _files(e, "predictions")

    def test_late_job_counts_missed_windows_and_never_backfills(self, cycle_env):
        e = cycle_env
        e["api"].add(e["pkg"])
        r = e["run"](TOP_TIP + _dt.timedelta(minutes=5), store="late")       # first run after tip-off
        assert r["snapshots"]["missed"] == 2 and r["snapshots"]["captured"] == 0 and not _files(e, "predictions", "late")
        # a snapshot taken in time whose inference could not run before tip-off is a missed prediction
        e["api"].releases.clear()
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=95))
        assert r["inference"][0]["status"] == "warehouse_release_refused"
        e["api"].add(e["pkg"])
        r = e["run"](TOP_TIP + _dt.timedelta(minutes=1))
        assert {i["status"] for i in r["inference"]} == {"prediction_missed"} and not _files(e, "predictions")
        again = e["run"](TOP_TIP + _dt.timedelta(minutes=2))
        evts = [x for f in sorted((e["tmp"] / "store" / "ledger").glob("*.jsonl"))
                for x in map(json.loads, f.read_text().splitlines()) if x["event"] == "prediction_missed"]
        assert len(evts) == 1 and again["inference"][0]["status"] == "prediction_missed"

    def test_provider_outage_is_degraded_then_recovers(self, cycle_env):
        e = cycle_env
        e["api"].add(e["pkg"])
        e["board"]["down"] = {TOP_TIP.astimezone(egl.EASTERN).strftime("%Y%m%d")}
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=95))
        assert r["exit_code"] == cyc.EXIT_DEGRADED and any(d.startswith("schedule_scan_failed") for d in r["degraded"])
        assert r["inference"][0]["status"] == "ok"                           # pregame capture is independent
        e["board"]["down"] = set()
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=35))
        assert r["ledger"]["failed"] == 0 and r["ledger"]["observed"] == 1

    def test_schedule_change_and_missing_game_keep_the_denominator_honest(self, cycle_env):
        e = cycle_env
        e["api"].add(e["pkg"])
        other_tip = TOP_TIP + _dt.timedelta(hours=1)
        e["board"]["day"] = [_board(TARGET, TOP_TIP), _board("999001", other_tip)]
        e["run"](TOP_TIP - _dt.timedelta(minutes=95))
        e["board"]["day"] = [_board(TARGET, TOP_TIP), _board("999001", other_tip + _dt.timedelta(minutes=30))]
        r = e["run"](TOP_TIP - _dt.timedelta(minutes=35))
        assert r["ledger"]["changed"] == 1
        e["board"]["day"] = [_board(TARGET, TOP_TIP, "post", "STATUS_FINAL")]   # 999001 vanished from the board
        r = e["run"](TOP_TIP + _dt.timedelta(hours=60))
        st = r["status"]
        assert st["eligible_games"] == 1 and st["capture_rate"] == 1.0
        assert any("ledger_incomplete" in a for a in st["alerts"])           # the vanished game is unresolved
        lines = egl.Ledger(e["tmp"] / "store" / "eligible").lines()
        assert [x["changed_fields"] for x in lines if x["event"] == "game_changed" and x["game"]["game_id"] == "999001"] \
            == [["scheduled_tipoff_utc"]]


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class TestResearchCommit:
    @pytest.fixture()
    def repo(self, tmp_path):
        r = tmp_path / "repo"
        r.mkdir()
        _git(r, "init", "-q")
        _git(r, "config", "user.email", "t@example.invalid")
        _git(r, "config", "user.name", "t")
        (r / "eligible").mkdir()
        (r / "eligible" / "ledger.jsonl").write_text('{"a":1}\n')
        (r / "predictions").mkdir()
        (r / "predictions" / "old.json").write_text("{}")
        _git(r, "add", ".")
        _git(r, "commit", "-q", "-m", "init")
        return r

    def test_additions_and_pure_appends_commit(self, repo):
        (repo / "eligible" / "ledger.jsonl").write_text('{"a":1}\n{"b":2}\n')
        (repo / "outcomes").mkdir()
        (repo / "outcomes" / "o.json").write_text("{}")
        r = cyc.commit_research(repo, "m", branch="research", push=False)
        assert r == {"committed": True, "pushed": False, "files": 2}

    @pytest.mark.parametrize("change", [
        lambda r: (r / "eligible" / "ledger.jsonl").write_text('{"a":9}\n'),        # rewrite, not append
        lambda r: (r / "predictions" / "old.json").write_text('{"x":1}'),           # overwrite a record
        lambda r: (r / "predictions" / "old.json").unlink(),                        # erase a record
    ])
    def test_rewrites_overwrites_and_deletions_are_refused(self, repo, change):
        change(repo)
        with pytest.raises(pco.StorageFailure):
            cyc.commit_research(repo, "m", branch="research", push=False)
        assert _git(repo, "log", "--oneline").stdout.count("\n") == 1



# --------------------------------------------------------------------------- 8D.3C B5: reconciliation exception scoping

from types import SimpleNamespace  # noqa: E402

from backend.services.data import player_eligibility as pel  # noqa: E402


def _obs(game, athlete, team_espn, day, team_id=None):
    return pel.Observation(game_id=game, athlete_id=athlete, team_id=team_id or int(team_espn), opponent_team_id=None,
                           team_espn_id=team_espn, date_utc=f"2026-01-{day:02d}T00:00:00+00:00", season=2026,
                           season_type=2, did_not_play=False, minutes=30.0, pts=10.0, reb=5.0, ast=3.0,
                           source_hash=f"h{game}{athlete}", franchise_game=True)


def _ctx(status):
    return pel.Context(team_game_status=status, pending_hashes=set(), zero_minute_baseline=set(),
                       unavailable_games=[], omitted_appearances={})


class TestExceptionScope:
    def test_frozen_row_rules_and_scoping(self):
        obs = [_obs("101", "a", "1", 1), _obs("101", "b", "2", 1),          # open exception, team 1 side only
               _obs("102", "a", "1", 2), _obs("102", "b", "2", 2),          # unknown cause, team 1 side
               _obs("103", "t", "3", 3), _obs("104", "t", "1", 4)]          # traded: team 3, then team 1
        status = {("101", "1"): "known_unresolved", ("102", "1"): "unexplained", ("103", "3"): "provider_inconsistency"}
        v = {(x.observation.game_id, x.observation.athlete_id): x for x in pel.evaluate_rows(obs, _ctx(status))}
        # open + explained: labels out, history kept; unknown cause: history unusable; opponent side untouched
        assert v[("101", "a")].usable_history and not v[("101", "a")].eligible("pts") and v[("101", "a")].eligible("participation")
        assert not v[("102", "a")].usable_history
        assert v[("101", "b")].usable_history and v[("101", "b")].eligible("pts") and v[("102", "b")].usable_history
        assert v[("103", "t")].usable_history and v[("103", "t")].team_game_status == "provider_inconsistency"   # earlier team
        hist = SimpleNamespace(by_athlete={a: [x for k, x in v.items() if k[1] == a] for a in ("a", "b", "t")})
        sc = pi.exception_scope(["101", "102", "103", "999", "104"], hist)
        assert set(sc["scoped"]) == {"101", "102", "103"}
        assert sc["scoped"]["101"] == {"1": "known_unresolved", "2": None}
        # 999: no rows anywhere (unknown identity); 104: present but classified clean although listed
        assert sc["unscoped"] == ["104", "999"]
        assert pi.exception_scope([], hist) == {"scoped": {}, "unscoped": []}


def _package_listing(base, out, listed):
    return wrel.package(base, out, role="prospective_base", generated_at=REL_GEN, parent_release=None,
                        source={"builder": "offline_fixture", "workflow_run_id": None, "commit": None,
                                "production_asset_digest": None},
                        validation={"status": "pass", "fixture": "offline_test_only",
                                    "quarantined_games": [], "unreconciled_games": listed})


@pytest.fixture()
def scoped_env(top_base, tmp_path, frozen, monkeypatch):
    """rel_env, but the release lists unreconciled games and the inference context may classify them."""
    monkeypatch.setattr(wrel, "MAX_STALENESS", _dt.timedelta(hours=72))
    v_ = _top_validator(top_base)
    real = pel.build_context

    def run(listed, status=None, name="s"):
        injected = dict(status or {})
        monkeypatch.setattr(pel, "build_context", lambda conn, m, specs, reconcile=None: (
            lambda c: (c.team_game_status.update(injected), c)[1])(real(conn, m, specs, reconcile)))
        t = FakeTransport()
        t.add(_package_listing(top_base, tmp_path / f"pkg-{name}", listed))
        at = TOP_TIP - _dt.timedelta(minutes=85)
        res = wrel.Resolver(t, tmp_path / f"cache-{name}", clock=lambda: at)
        return e2e.run_pipeline_release(_snap_window(tmp_path, "T-90"), tmp_path / name, res, tmp_path / f"work-{name}",
                                        _e2e_sources(), clock=_ticking(at, _dt.timedelta(milliseconds=1)),
                                        validator=v_, manifest=v_.manifest, specs=[], frozen=frozen)
    return run, tmp_path


def _players(tmp, name, r):
    return {p["athlete_id"]: p for p in json.loads((tmp / name / r["prediction_record"]).read_text())["players"]}


class TestScopedReleaseInference:
    def test_unrelated_open_exception_no_longer_blocks_inference(self, scoped_env):
        run, tmp = scoped_env
        base = run([], name="clean")
        r = run(["g000"], {("g000", "1"): "known_unresolved"}, name="open")
        assert r["status"] == "ok", r
        rec = json.loads((tmp / "open" / r["prediction_record"]).read_text())
        assert rec["warehouse_release"]["base"]["unreconciled_games"] == ["g000"]       # preserved, never filtered
        assert pi.verify_record(rec)
        a, b = _players(tmp, "clean", base), _players(tmp, "open", r)
        assert {k: v["predictions"] for k, v in a.items()} == {k: v["predictions"] for k, v in b.items()}

    def test_unknown_cause_inside_the_window_makes_only_that_side_abstain(self, scoped_env):
        run, tmp = scoped_env
        last = f"g{TOP_DAYS - 1:03d}"
        r = run([last], {(last, "1"): "unexplained"}, name="unknown")
        assert r["status"] == "ok", r
        pl = _players(tmp, "unknown", r)
        p0, q0 = pl["p0"], pl["q0"]
        assert p0["status"] == "abstained" and p0["abstention_reasons"] == [
            "participation_ineligible:feature_window_unusable", "conditional_ineligible:feature_window_unusable"]
        assert p0["paired_eligible"] == {k: False for k in p0["paired_eligible"]}
        assert p0["baseline_8b"]["status"] == "abstained"                     # identical gate for 8B
        # the opponent side of the same game is unaffected, for both pipelines alike
        assert q0["status"] == "predicted" and q0["paired_eligible"]["participation"]
        for p in (p0, q0):
            lg, b8 = p.get("predictions") or {}, (p.get("baseline_8b") or {}).get("predictions") or {}
            assert bool(lg.get("conditional_on_playing")) == bool(b8.get("conditional_on_playing"))

    def test_unscoped_listing_refuses_the_game(self, scoped_env):
        run, tmp = scoped_env
        for listed, name in ((["401000000"], "unknown_id"), (["g000"], "clean_but_listed")):
            r = run(listed, name=name)
            assert r["status"] == "inference_refused" and "unreconciled_game_not_scoped" in r["reason"], r
            assert not (tmp / name / "predictions").exists()

    def test_integrity_failures_still_halt(self, scoped_env):
        run, tmp = scoped_env
        r = run(["g000"], {("g000", "1"): "known_unresolved"}, name="ok")
        good = json.loads((tmp / "ok" / r["prediction_record"]).read_text())["warehouse_release"]
        bad = json.loads(json.dumps(good))
        bad["base"]["unreconciled_games"] = []                   # silently filtered after sealing
        assert "base_reference_seal" in pi.warehouse_release_errors(
            {**bad, "provenance_sha256": snaps.content_sha256({k: v for k, v in bad.items() if k != "provenance_sha256"})},
            {"warehouse_sha256": good["final_sqlite_sha256"]}, TOP_TIP, TOP_TIP - _dt.timedelta(hours=4))
        assert pi.warehouse_release_errors({**good, "final_sqlite_sha256": "x"}, {}, TOP_TIP, TOP_TIP) == ["provenance_seal"]


# --------------------------------------------------------------------------- pregame subgroup labels (dual-stream task 2)

def _sample(**f):
    base = {"rest_days": 3.0, "minutes_l10_mean": 20.0, "dnp_last_10_team_games": 0.0, "team_changed_l10": 0.0,
            "listed_last_10": 10.0, "appearances_l10": 10.0}
    wr_ = f.pop("_l10", [])
    return SimpleNamespace(features={**base, **f}, window_reasons={3: [], 5: [], 10: wr_})


class TestSubgroupLabels:
    @pytest.mark.parametrize("f,key,want", [
        ({"rest_days": 1.49}, "back_to_back", "back_to_back"), ({"rest_days": 1.5}, "back_to_back", "rested"),
        ({"rest_days": None}, "back_to_back", "indeterminate"),
        ({"minutes_l10_mean": 14.99}, "low_minutes_l10", "low"), ({"minutes_l10_mean": 15.0}, "low_minutes_l10", "rotation"),
        ({"minutes_l10_mean": None}, "low_minutes_l10", "indeterminate"),
        ({"dnp_last_10_team_games": 0.0}, "dnp_l10", "0"), ({"dnp_last_10_team_games": 1.0}, "dnp_l10", "1-3"),
        ({"dnp_last_10_team_games": 3.0}, "dnp_l10", "1-3"), ({"dnp_last_10_team_games": 4.0}, "dnp_l10", "4+"),
        ({"dnp_last_10_team_games": 0.0, "listed_last_10": 0.0}, "dnp_l10", "indeterminate"),     # no history
        ({"team_changed_l10": 1.0}, "team_changed_l10", "changed"), ({"team_changed_l10": 0.0}, "team_changed_l10", "same"),
        ({"team_changed_l10": 0.0, "appearances_l10": 0.0}, "team_changed_l10", "indeterminate"),
        ({"team_changed_l10": 0.0, "_l10": ["feature_history_gap"]}, "team_changed_l10", "indeterminate"),
        ({"team_changed_l10": 1.0, "_l10": ["feature_history_gap"]}, "team_changed_l10", "changed"),
        ({"minutes_l10_mean": 8.0, "_l10": ["insufficient_history"]}, "low_minutes_l10", "low"),   # 8D.1 rule kept
    ])
    def test_boundaries_and_indeterminate(self, f, key, want):
        out = pi.subgroup_labels(_sample(**f))
        assert out["schema"] == "pregame-subgroup-labels-1" and out["status"] == "assembled"
        assert out["labels"][key] == want

    def test_labels_are_sealed_and_shared_by_both_pipelines(self, rel_env):
        r = rel_env["run"]()
        assert r["status"] == "ok", r
        rec = _record(rel_env, r)
        assert pi.verify_record(rec)
        for p in rec["players"]:
            sl = p["subgroup_labels"]
            assert sl["schema"] == "pregame-subgroup-labels-1"
            if p["status"] == "predicted":
                assert sl["status"] == "assembled" and set(sl["labels"]) == {
                    "back_to_back", "low_minutes_l10", "dnp_l10", "team_changed_l10"}
                assert sl["values"]["rest_days"] is None or isinstance(sl["values"]["rest_days"], float)
            # one block per player: LightGBM and 8B are scored on the same key, so they share it
            assert "subgroup_labels" not in p["baseline_8b"]
        tampered = json.loads(json.dumps(rec))
        p0 = next(p for p in tampered["players"] if p["subgroup_labels"]["status"] == "assembled")
        p0["subgroup_labels"]["labels"]["back_to_back"] = "rested" if p0["subgroup_labels"]["labels"]["back_to_back"] != "rested" else "back_to_back"
        assert not pi.verify_record(tampered)

    def test_labels_never_change_a_prediction(self, rel_env, monkeypatch):
        a = _record(rel_env, rel_env["run"](store="with"), "with")
        monkeypatch.setattr(pi, "subgroup_labels", lambda s: {"schema": "x", "status": "assembled", "labels": {}})
        b = _record(rel_env, rel_env["run"](store="without"), "without")
        strip = lambda rec: [{k: v for k, v in p.items() if k != "subgroup_labels"} for p in rec["players"]]
        assert strip(a) == strip(b)
