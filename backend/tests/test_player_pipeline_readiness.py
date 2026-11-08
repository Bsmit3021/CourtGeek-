"""Step 8D.0 pipeline readiness: test isolation, candidate categories, joint population, frozen reloads.

Small `tmp_path` warehouses go through the real eligibility, feature and
Step 8B split code. Needs the research extra; see research_env.
"""
from __future__ import annotations

import dataclasses
import gzip
import json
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
