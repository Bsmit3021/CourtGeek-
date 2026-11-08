"""Step 8C.1 LightGBM minutes challenger: leakage, split integrity, reproducibility, inference.

Small `tmp_path` warehouses go through the real eligibility, feature and
Step 8B split code. Needs the research extra; see research_env.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from backend.tests.research_env import require_lightgbm  # noqa: E402

require_lightgbm()

from backend.scripts import research_player_minutes_lgbm as script  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.tests.test_player_baselines import by_key, items  # noqa: E402
from backend.tests.test_player_eligibility import (  # noqa: E402,F401  (wh is a fixture)
    balanced_game, manifest, row, team, wh,
)

START = dt.date(2025, 11, 1)
DAYS = 90
CONFIG = pm.Config(
    baseline=pb.Config(train_end="2026-01-01T12:00:00+00:00", validation_end="2026-01-16T12:00:00+00:00"),
    inner_holdout_days=15, max_rounds=40, early_stopping_rounds=10, bootstrap_reps=50,
    grid=((("objective", "regression"), ("num_leaves", 4), ("min_data_in_leaf", 5)),
          (("objective", "regression_l1"), ("num_leaves", 4), ("min_data_in_leaf", 5))))


def day(d: int) -> str:
    return (START + dt.timedelta(days=d)).isoformat()


def long_season(wh):
    """Five athletes on one team over 90 days, minutes varying with a deterministic pattern."""
    a, b = team(wh, "1"), team(wh, "2")
    for d in range(DAYS):
        gid = f"g{d:03d}"
        balanced_game(wh, gid, day(d), a, b)
        for k, (name, base) in enumerate((("s1", 34), ("s2", 30), ("r1", 22), ("r2", 15), ("b1", 8))):
            if name == "r2" and d % 4 == 0:
                row(wh, gid, name, a, b, dnp=1)
                continue
            minutes = base + (d * (k + 3)) % 7 - 3 + (4 if d % 9 == k else 0)
            row(wh, gid, name, a, b, minutes=float(minutes), pts=float(minutes // 2), reb=float(k + d % 3),
                ast=float((d + k) % 5))
    return a, b


@pytest.fixture()
def season(wh):
    long_season(wh)
    return items(wh)


def minutes_data(rows):
    return pb.datasets(pb.split(rows, CONFIG.baseline))["minutes"]


class TestLeakage:
    def test_inputs_are_approved_pregame_features_only(self):
        pm.assert_inputs_safe(pm.FEATURES)
        assert not set(pm.FEATURES) & set(pf.BANNED_FEATURES)
        assert not set(pm.FEATURES) & set(pm.EXCLUDED_FEATURES)
        for bad in ("minutes", "starter", "spread_home", "ml_home", "total_points", "team_id", "opponent_team_id",
                    "did_not_play", "target_minutes", "minutes_l20_mean"):
            with pytest.raises(pf.LeakageError):
                pm.assert_inputs_safe([bad])

    def test_target_and_future_rows_never_change_a_prediction(self, wh, season):
        data = minutes_data(season)
        model, _ = pm.fit(data["train"], CONFIG.params(dict(CONFIG.grid[0])), 20)
        key = f"g070:s1"
        before = model.predict([by_key(season)[key]])
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET minutes = 48, pts = 60, reb = 20, ast = 20, starter = 1 "
                      "WHERE game_id >= 'g070'")
        after_item = by_key(items(wh))[key]
        assert after_item.y("minutes") == 48.0                     # the target moved
        assert model.predict([after_item]) == pytest.approx(before, abs=0)

    def test_the_test_split_is_never_read_and_validation_never_trains(self, season, monkeypatch):
        data = minutes_data(season)
        test_keys = {i.key for i in data["test"]}
        validation_keys = {i.key for i in data["validation"]}
        seen = []
        real_matrix, real_fit = pm.matrix, pm.fit
        monkeypatch.setattr(pm, "matrix", lambda rows: (seen.append({i.key for i in rows}), real_matrix(rows))[1])
        fitted = []
        monkeypatch.setattr(pm, "fit", lambda rows, *a, **k: (fitted.append({i.key for i in rows}),
                                                               real_fit(rows, *a, **k))[1])
        result = pm.run(season, CONFIG)
        assert test_keys and not test_keys & set().union(*seen)
        assert fitted and not validation_keys & set().union(*fitted)
        assert result.metrics["test"] == "not evaluated in Step 8C.1"
        assert {p["split"] for p in result.predictions} == {"validation"}


class TestSplits:
    def test_samples_and_frozen_test_digest_are_the_step8b_ones(self, season):
        data = minutes_data(season)
        frozen = []
        result = pm.run(season, CONFIG, on_frozen=frozen.append)
        assert frozen[0]["eligible"] == {n: len(r) for n, r in data.items()}
        assert frozen[0]["test_keys_sha256"] == pb.keys_digest(data["test"])
        assert frozen[0]["test_evaluated"] is False
        assert [p["key"] for p in result.predictions] == [i.key for i in data["validation"]]
        assert result.metrics["validation"]["lightgbm"]["n"] == result.metrics["validation"]["minutes_l5"]["n"]

    def test_the_inner_holdout_is_inside_training_and_after_inner_train(self, season):
        data = minutes_data(season)
        inner = pm.inner_split(data["train"], CONFIG)
        train_end, _ = CONFIG.baseline.boundaries
        assert inner["inner_train"] and inner["inner_holdout"]
        assert max(i.sample.start for i in inner["inner_train"]) < min(i.sample.start for i in inner["inner_holdout"])
        assert max(i.sample.start for i in inner["inner_holdout"]) < train_end
        assert not {i.sample.game_id for i in inner["inner_train"]} & {i.sample.game_id for i in inner["inner_holdout"]}

    def test_rows_after_the_training_boundary_are_refused(self, season):
        data = minutes_data(season)
        with pytest.raises(pf.LeakageError):
            pm.inner_split(data["train"] + data["validation"], CONFIG)


class TestReproducibility:
    def test_a_fixed_configuration_reproduces_the_model_and_metrics(self, season):
        first, second = pm.run(season, CONFIG), pm.run(season, CONFIG)
        assert first.model.to_string() == second.model.to_string()
        dump = lambda r: json.dumps([r.split_manifest, r.tuning, r.metrics, r.importance, r.predictions],
                                    sort_keys=True, default=str)
        assert dump(first) == dump(second)

    def test_the_grid_choice_is_recorded_with_every_trial(self, season):
        result = pm.run(season, CONFIG)
        assert len(result.tuning["trials"]) == len(CONFIG.grid)
        assert result.tuning["chosen"] in result.tuning["trials"]
        assert result.params["num_threads"] == 1 and result.params["deterministic"] is True


class TestInference:
    def test_a_saved_model_predicts_identically_and_within_bounds(self, season):
        data = minutes_data(season)
        result = pm.run(season, CONFIG)
        loaded = pm.MinutesModel.from_string(result.model.to_string())
        p = loaded.predict(data["validation"])
        assert np.array_equal(p, result.model.predict(data["validation"]))
        assert np.all((p >= 0) & (p <= pm.MINUTES_CEILING))
        assert loaded.features == pm.FEATURES

    def test_inputs_must_match_and_be_present(self, season):
        data = minutes_data(season)
        model = pm.run(season, CONFIG).model
        with pytest.raises(ValueError):
            pm.MinutesModel(model.booster, pm.FEATURES[:-1]).predict(data["validation"])
        item = data["validation"][0]
        del item.sample.features["rest_days"]
        with pytest.raises(KeyError):
            model.predict([item])

    def test_a_missing_optional_input_stays_missing(self, season):
        data = minutes_data(season)
        item = data["validation"][0]
        item.sample.features["rest_days"] = None
        assert np.isnan(pm.matrix([item])[0, pm.FEATURES.index("rest_days")])
        assert np.isfinite(pm.run(season, CONFIG).model.predict([item])).all()


class TestEvaluation:
    def test_bootstrap_of_identical_predictions_is_exactly_zero(self, season):
        rows = minutes_data(season)["validation"]
        y = np.array([i.y("minutes") for i in rows])
        p = y + 1.0
        b = pm.paired_bootstrap(rows, y, p, p.copy(), 20, 1)
        assert b["mae_difference"] == 0 and b["mae_difference_ci95"] == [0.0, 0.0]
        assert b["games"] == len({i.sample.game_id for i in rows})

    def test_check_baseline_refuses_a_different_step8b_split(self, tmp_path):
        (tmp_path / "split_manifest.json").write_text(json.dumps(
            {"warehouse_sqlite_sha256": "w", "eligible": {"minutes": {"train": 1}},
             "test_keys_sha256": {"minutes": "x"}}))
        (tmp_path / "feature_schema.json").write_text("{}")
        (tmp_path / "selection.json").write_text(json.dumps({"selected": {"minutes": "minutes_l5"}}))
        ok = script.check_baseline(tmp_path, "w", {"eligible": {"train": 1}, "test_keys_sha256": "x"})
        assert ok["matches"] and ok["step8b_selected_minutes"] == "minutes_l5"
        with pytest.raises(SystemExit, match="does not match Step 8B"):
            script.check_baseline(tmp_path, "w", {"eligible": {"train": 1}, "test_keys_sha256": "y"})

    def test_the_script_refuses_a_warehouse_that_fails_integrity(self, wh, tmp_path):
        long_season(wh)
        wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        wh.close()
        with pytest.raises(SystemExit, match="integrity"):
            script.run(tmp_path / "w.sqlite", tmp_path / "out", CONFIG, manifest(), [], None)
        assert not (tmp_path / "out").exists()
