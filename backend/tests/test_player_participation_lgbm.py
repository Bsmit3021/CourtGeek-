"""Step 8C.3 LightGBM participation classifier: labels, leakage, calibration, reproducibility.

Small `tmp_path` warehouses go through the real eligibility, feature and
Step 8B split code. Needs the research extra; see research_env.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json

import numpy as np
import pytest

from backend.tests.research_env import require_lightgbm  # noqa: E402

require_lightgbm()

from backend.scripts import research_player_participation_lgbm as script  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.tests.test_player_baselines import by_key, items  # noqa: E402
from backend.tests.test_player_eligibility import (  # noqa: E402,F401  (wh is a fixture)
    balanced_game, manifest, row, team, wh,
)

START = dt.date(2025, 11, 1)
DAYS = 90
ZERO_GAME = "g030"
CONFIG = pp.Config(
    baseline=pb.Config(train_end="2026-01-01T12:00:00+00:00", validation_end="2026-01-16T12:00:00+00:00"),
    inner_holdout_days=15, min_history_days=15, max_rounds=40, early_stopping_rounds=10, bootstrap_reps=50,
    grid=((("num_leaves", 4), ("min_data_in_leaf", 5)), (("num_leaves", 7), ("min_data_in_leaf", 10))))
#: athlete -> does he sit out on day d
PATTERN = {"s1": lambda d: False, "s2": lambda d: d % 11 == 0, "r1": lambda d: d % 5 == 0,
           "r2": lambda d: d % 3 == 0, "b1": lambda d: d % 3 != 0, "b2": lambda d: (d // 4) % 2 == 0,
           "z": lambda d: d % 7 == 3}


def day(d: int) -> str:
    return (START + dt.timedelta(days=d)).isoformat()


def season(wh, zero_minutes=True):
    a, b = team(wh, "1"), team(wh, "2")
    for d in range(DAYS):
        gid = f"g{d:03d}"
        balanced_game(wh, gid, day(d), a, b)
        for k, (name, sits) in enumerate(PATTERN.items()):
            if sits(d):
                row(wh, gid, name, a, b, dnp=1)
            elif name == "z" and gid == ZERO_GAME and zero_minutes:
                row(wh, gid, name, a, b, minutes=0.0, pts=0.0, reb=0.0, ast=0.0)
            else:
                row(wh, gid, name, a, b, minutes=float(30 - 3 * k + d % 5), pts=float(10 + d % 4),
                    reb=4.0, ast=2.0)
    return a, b


VERIFIED = manifest(zero=[f"{ZERO_GAME}:z:h-{ZERO_GAME}-z"])


@pytest.fixture()
def rows(wh):
    season(wh)
    return items(wh, VERIFIED)


def participation(rs):
    return pb.datasets(pb.split(rs, CONFIG.baseline))["participation"]


def dump(r: pp.Result) -> str:
    return json.dumps([r.split_manifest, r.tuning, r.calibration, r.metrics, r.importance, r.population,
                       r.predictions], sort_keys=True, default=str)


class TestLabels:
    def test_dnp_is_zero_and_an_appearance_is_one(self, rows):
        k = by_key(rows)
        assert k["g000:r1"].y("participation") == 0.0           # day 0: r1 sits
        assert k["g001:r1"].y("participation") == 1.0
        assert k["g000:r1"].verdict.eligible("participation")

    def test_a_verified_zero_minute_appearance_is_a_played_label(self, rows):
        zero = by_key(rows)[f"{ZERO_GAME}:z"]
        assert zero.verdict.observation.minutes == 0 and not zero.verdict.observation.did_not_play
        assert zero.y("participation") == 1.0 and zero.verdict.eligible("minutes")
        assert zero.key in {i.key for i in participation(rows)["train"]}
        assert pp.unverified_zero_minute(rows) == []

    def test_an_unverified_zero_minute_appearance_stops_the_run(self, wh):
        season(wh)
        rs = items(wh, manifest())                               # no verified baseline
        assert pp.unverified_zero_minute(rs) == [f"{ZERO_GAME}:z"]
        with pytest.raises(pf.LeakageError, match="ambiguous"):
            pp.run(rs, CONFIG)


class TestLeakage:
    def test_inputs_are_approved_pregame_features_only(self):
        pp.assert_inputs_safe(pp.FEATURES)
        assert not set(pp.FEATURES) & set(pf.BANNED_FEATURES)
        for bad in ("did_not_play", "participation", "starter", "minutes", "spread_home", "ml_home", "team_id",
                    "dnp_reason", "frequency_target"):
            with pytest.raises(pf.LeakageError):
                pp.assert_inputs_safe([bad])

    def test_the_target_and_later_rows_never_change_a_prediction(self, wh, rows):
        data = participation(rows)
        model, _ = pp.fit(data["train"], CONFIG.params(dict(CONFIG.grid[0])), 20)
        key = "g070:r2"
        before = model.predict([by_key(rows)[key]])
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET did_not_play = 1 - did_not_play, starter = 1 "
                      "WHERE game_id >= 'g070'")
        after = by_key(items(wh, VERIFIED))[key]
        assert after.y("participation") != by_key(rows)[key].y("participation")      # the label moved
        assert np.array_equal(model.predict([after]), before)

    def test_the_test_split_is_never_read_and_validation_never_trains(self, rows, monkeypatch):
        data = participation(rows)
        test_keys, validation_keys = {i.key for i in data["test"]}, {i.key for i in data["validation"]}
        seen, fitted = [], []
        real_matrix, real_fit = pp.matrix, pp.fit
        monkeypatch.setattr(pp, "matrix", lambda rs: (seen.append({i.key for i in rs}), real_matrix(rs))[1])
        monkeypatch.setattr(pp, "fit", lambda rs, *a, **k: (fitted.append({i.key for i in rs}),
                                                             real_fit(rs, *a, **k))[1])
        result = pp.run(rows, CONFIG)
        assert test_keys and not test_keys & set().union(*seen)
        assert fitted and not validation_keys & set().union(*fitted)
        assert result.metrics["test"] == "not evaluated in Step 8C.3"
        assert {p["split"] for p in result.predictions} == {"validation"}
        assert result.split_manifest["test_keys_sha256"] == pb.keys_digest(data["test"])
        assert result.split_manifest["test_evaluated"] is False


class TestChronology:
    def test_each_out_of_fold_month_is_scored_by_a_model_of_earlier_rows(self, rows):
        train = participation(rows)["train"]
        calls = []

        def spy(fit_rows, params, rounds):
            calls.append(max(i.sample.start for i in fit_rows))
            return pp.fit(fit_rows, params, rounds)

        oof, folds = pp.oof_probabilities(train, CONFIG.params(dict(CONFIG.grid[0])), 10, CONFIG, fit_fn=spy)
        assert folds and len(calls) == len(folds)
        embargo = dt.timedelta(days=CONFIG.baseline.embargo_days)
        for fold, last in zip(folds, calls):
            assert last < pf.parse_time(fold["fold"]) - embargo
        by = by_key(train)
        for key, entry in oof.items():
            assert by[key].sample.start >= pf.parse_time(entry["fold"])

    def test_out_of_fold_data_refuses_validation_rows(self, rows):
        data = participation(rows)
        with pytest.raises(pf.LeakageError):
            pp.oof_probabilities(data["train"] + data["validation"], CONFIG.params(dict(CONFIG.grid[0])), 10,
                                 CONFIG)

    def test_the_inner_holdout_is_inside_training(self, rows):
        inner = pp.inner_split(participation(rows)["train"], CONFIG)
        train_end, _ = CONFIG.baseline.boundaries
        assert inner["inner_train"] and inner["inner_holdout"]
        assert max(i.sample.start for i in inner["inner_train"]) < min(i.sample.start for i in inner["inner_holdout"])
        assert max(i.sample.start for i in inner["inner_holdout"]) < train_end


class TestCalibrationLeakage:
    def test_calibrators_are_fitted_on_training_rows_only(self, rows):
        data = participation(rows)
        result = pp.run(rows, CONFIG)
        train_end, _ = CONFIG.baseline.boundaries
        inner_end = train_end - dt.timedelta(days=CONFIG.inner_holdout_days)
        fit = result.calibration["fit"]
        assert pf.parse_time(str(fit["all_oof"]["last"])) < train_end
        assert pf.parse_time(str(fit["calibration_fit"]["last"])) < inner_end
        assert pf.parse_time(str(fit["calibration_select"]["first"])) >= inner_end
        train_keys = {i.key for i in data["train"]}
        oof_keys = [i for i in data["train"] if pf.parse_time(str(fit["all_oof"]["first"])) <= i.sample.start]
        assert result.calibration["fit_keys_sha256"] == pb.keys_digest(oof_keys)
        assert {i.key for i in oof_keys} <= train_keys

    def test_validation_labels_cannot_move_the_model_or_the_calibrators(self, rows):
        first = pp.run(rows, CONFIG)
        validation = {i.key for i in participation(rows)["validation"]}
        flipped = []
        for i in rows:
            if i.key in validation:
                o = i.verdict.observation
                i = pb.Item(i.sample, dataclasses.replace(
                    i.verdict, observation=dataclasses.replace(o, did_not_play=not o.did_not_play)))
            flipped.append(i)
        second = pp.run(flipped, CONFIG)
        assert first.model.to_string() == second.model.to_string()
        assert first.calibration == second.calibration and first.tuning == second.tuning
        assert first.metrics["validation"] != second.metrics["validation"]          # only the scores move


class TestProbabilityBounds:
    def test_every_validation_probability_is_strictly_inside_0_1(self, rows):
        result = pp.run(rows, CONFIG)
        for p in result.predictions:
            for name in (*[f"lightgbm_{m}" for m in pp.METHODS], *pp.BASELINES):
                assert 0.0 < p[name] < 1.0

    def test_calibrators_stay_bounded_and_monotone_on_extreme_scores(self):
        rng = np.random.default_rng(1)
        p = rng.uniform(0.01, 0.99, 4000)
        y = (rng.uniform(size=4000) < p).astype(float)
        grid = np.array([0.0, 1e-12, 0.001, 0.3, 0.5, 0.7, 0.999, 1 - 1e-12, 1.0])
        for method in pp.METHODS:
            q = pp.fit_calibrator(method, p, y, CONFIG).apply(grid)
            assert np.all((q > 0) & (q < 1)) and np.all(np.diff(q) >= 0)
        platt = pp.fit_platt(p, y, CONFIG.platt_l2)
        assert platt.params["a"] == pytest.approx(1.0, abs=0.15) and platt.params["b"] == pytest.approx(0, abs=0.15)

    def test_isotonic_pools_adjacent_violators(self):
        c = pp.fit_isotonic(np.array([0.1, 0.2, 0.3, 0.4]), np.array([0.0, 1.0, 0.0, 1.0]))
        assert c.params["x"] == pytest.approx([0.1, 0.25, 0.4]) and c.params["y"] == pytest.approx([0.0, 0.5, 1.0])
        assert c.apply(np.array([0.1]))[0] == pytest.approx(pp.EPS)

    def test_a_saved_model_predicts_identically(self, rows):
        result = pp.run(rows, CONFIG)
        rs = participation(rows)["validation"]
        loaded = pp.ParticipationModel.from_string(result.model.to_string())
        assert np.array_equal(loaded.predict(rs), result.model.predict(rs))
        restored = pp.Calibrator(**result.calibration["calibrators"]["isotonic"])
        assert np.array_equal(restored.apply(loaded.predict(rs)), result.calibrators["isotonic"].apply(
            result.model.predict(rs)))


class TestReproducibility:
    def test_a_fixed_configuration_reproduces_every_output(self, rows):
        first, second = pp.run(rows, CONFIG), pp.run(rows, CONFIG)
        assert first.model.to_string() == second.model.to_string()
        assert dump(first) == dump(second)
        assert first.params["num_threads"] == 1 and first.params["deterministic"] is True

    def test_the_baselines_are_the_step8b_ones_on_identical_rows(self, rows):
        result = pp.run(rows, CONFIG)
        data = participation(rows)
        cands, _ = pb.participation_candidates(data["train"], CONFIG.baseline)
        y = pp.labels(data["validation"])
        for name in pp.BASELINES:
            assert result.metrics["validation"][name]["log_loss"] == pb.classification_metrics(
                y, cands[name](data["validation"]), CONFIG.baseline.calibration_bins)["log_loss"]
        assert {m["n"] for m in result.metrics["validation"].values()} == {len(data["validation"])}


class TestBootstrap:
    def test_identical_predictions_differ_by_exactly_zero(self, rows):
        rs = participation(rows)["validation"]
        y = pp.labels(rs)
        p = np.clip(0.2 + 0.6 * y, 0.01, 0.99)
        b = pp.paired_bootstrap(rs, y, p, p.copy(), 10, 20, 1)
        for m in ("brier", "log_loss", "ece"):
            assert b[f"{m}_difference"] == 0 and b[f"{m}_difference_ci95"] == [0.0, 0.0]
        assert b["games"] == len({i.sample.game_id for i in rs})

    def test_point_differences_match_the_unresampled_metrics(self, rows):
        rs = participation(rows)["validation"]
        y = pp.labels(rs)
        a, c = np.full(len(y), 0.7), np.where(y == 1, 0.9, 0.3)
        b = pp.paired_bootstrap(rs, y, c, a, 10, 20, 1)
        ma, mc = pb.classification_metrics(y, a, 10), pb.classification_metrics(y, c, 10)
        assert b["brier_difference"] == pytest.approx(mc["brier"] - ma["brier"])
        assert b["log_loss_difference"] == pytest.approx(mc["log_loss"] - ma["log_loss"])
        assert b["ece_difference"] == pytest.approx(mc["calibration"]["ece"] - ma["calibration"]["ece"])


class TestPopulation:
    def test_candidates_come_from_earlier_box_scores_never_the_target(self, wh):
        a, b = season(wh)
        balanced_game(wh, "g200", "2026-03-01", a, b)
        row(wh, "g200", "s1", a, b)
        row(wh, "g200", "debut", a, b)                          # first ever listing
        rs = items(wh, VERIFIED)
        candidate, _ = pp.population_audit(rs)
        assert candidate["g200:s1"] is True
        assert candidate["g200:debut"] is False                 # only the target box score lists him
        assert candidate["g001:s1"] is True and candidate["g000:s1"] is False
        # Players listed earlier but absent from g200 are pregame candidates with no label.
        # Team 1: everyone but s1. Team 2: the ten one-game opponents of its last ten games.
        assert pp.pregame_only_candidates(rs, {"g200"}) == (len(PATTERN) - 1) + 10

    def test_a_player_who_last_appeared_for_another_team_is_not_a_candidate(self, wh):
        a, b = season(wh)
        c = team(wh, "3")
        balanced_game(wh, "g150", "2026-02-10", c, b)
        row(wh, "g150", "r1", c, b)                             # traded: now listed by team 3
        balanced_game(wh, "g151", "2026-02-12", a, b)
        row(wh, "g151", "r1", a, b)                             # back with team 1 two days later
        candidate, _ = pp.population_audit(items(wh, VERIFIED))
        assert candidate["g150:r1"] is False and candidate["g151:r1"] is False

    def test_removing_a_target_row_does_not_change_anyone_elses_status(self, wh):
        season(wh)
        before, _ = pp.population_audit(items(wh, VERIFIED))
        with wh.transaction() as c:
            c.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g050' AND athlete_id = 'r1'")
        after, _ = pp.population_audit(items(wh, VERIFIED))
        assert {k: v for k, v in before.items() if k != "g050:r1"} == after


class TestScript:
    def test_check_baseline_refuses_a_different_step8b_split(self, tmp_path):
        (tmp_path / "split_manifest.json").write_text(json.dumps(
            {"warehouse_sqlite_sha256": "w", "eligible": {"participation": {"train": 1}},
             "test_keys_sha256": {"participation": "x"}}))
        (tmp_path / "selection.json").write_text(json.dumps({"selected": {"participation": "logistic"}}))
        ok = script.check_baseline(tmp_path, "w", {"eligible": {"train": 1}, "test_keys_sha256": "x"})
        assert ok["matches"] and ok["step8b_selected_participation"] == "logistic"
        with pytest.raises(SystemExit, match="does not match Step 8B"):
            script.check_baseline(tmp_path, "w", {"eligible": {"train": 1}, "test_keys_sha256": "y"})

    def test_check_reproduced_refuses_baselines_that_drift_from_step8b(self, tmp_path):
        entry = {"n": 5, "brier": 0.1, "log_loss": 0.3, "calibration": {"ece": 0.02}}
        (tmp_path / "metrics.json").write_text(json.dumps(
            {"validation": {"participation": {n: entry for n in pp.BASELINES}}}))
        ok = script.check_reproduced(tmp_path, {n: entry for n in pp.BASELINES})
        assert ok["checked"]
        drift = dict(entry, log_loss=0.3001)
        with pytest.raises(SystemExit, match="does not reproduce"):
            script.check_reproduced(tmp_path, {**{n: entry for n in pp.BASELINES}, "logistic": drift})

    def test_the_script_refuses_a_warehouse_that_fails_integrity(self, wh, tmp_path):
        season(wh)
        wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        wh.close()
        with pytest.raises(SystemExit, match="integrity"):
            script.run(tmp_path / "w.sqlite", tmp_path / "out", CONFIG, manifest(), [], None)
        assert not (tmp_path / "out").exists()
