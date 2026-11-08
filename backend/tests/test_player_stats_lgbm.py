"""Step 8C.2 LightGBM PTS/REB/AST: leakage, minutes-projection chronology, eligibility,
data isolation, opponent context and reproducibility.

Small `tmp_path` warehouses through the real eligibility, feature and Step 8B
split code. Needs the research extra; see research_env.
"""
from __future__ import annotations

import datetime as dt
import json
import sys

import numpy as np
import pytest

from backend.tests.research_env import ENV, require_lightgbm

require_lightgbm()

from backend.scripts import research_player_stats_lgbm as script  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_stats_lgbm as ps  # noqa: E402
from backend.tests.test_player_baselines import by_key, items  # noqa: E402
from backend.tests.test_player_eligibility import manifest, wh  # noqa: E402,F401  (wh is a fixture)
from backend.tests.test_player_minutes_lgbm import CONFIG as MINUTES_CONFIG, long_season  # noqa: E402

CONFIG = ps.Config(minutes=MINUTES_CONFIG, min_history_days=20,
                   shapes=((("num_leaves", 4), ("min_data_in_leaf", 5)),))


def opponent(wh):
    return of.load(wh.conn)


def with_team_totals(wh):
    """Team box totals (the fixture's games carry scores only), varied per game."""
    with wh.transaction() as c:
        c.execute("UPDATE games SET home_reb = 40 + rowid % 7, away_reb = 38 + rowid % 5, "
                  "home_ast = 20 + rowid % 4, away_ast = 22 + rowid % 6")


@pytest.fixture()
def season(wh):
    long_season(wh)
    with_team_totals(wh)
    return items(wh)


def run(wh, rows=None):
    return ps.run(rows if rows is not None else items(wh), opponent(wh), CONFIG)


def data_of(rows):
    return pb.datasets(pb.split(rows, CONFIG.baseline))


def preds(result, stat, key, name="lightgbm_l2_full"):
    return next(p[name] for p in result.predictions if p["target"] == stat and p["key"] == key)


class TestLeakage:
    def test_inputs_are_approved_and_never_the_target_minutes(self):
        for stat in ps.TARGETS:
            for inp in ps.INPUT_SETS:
                names = ps.inputs(stat, inp)
                assert "minutes" not in names and not set(names) & pf.BANNED_FEATURES
                assert ("pred_minutes_lgbm" in names) == (inp != "no_minutes_projection")
                assert (of.FEATURES[0] in names) == (inp != "no_opponent")
        for bad in ("minutes", "pts", "starter", "spread_home", "home_reb", "pts_rate_l10_x_minutes",
                    "team_id", "opp_allowed_pts_l5", "pred_minutes_actual"):
            with pytest.raises(pf.LeakageError):
                ps.assert_inputs_safe([bad])

    def test_target_and_later_games_change_no_model_or_prediction(self, wh, season):
        first = run(wh, season)
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET minutes = 48, pts = 60, reb = 25, ast = 20, starter = 1 "
                      "WHERE game_id >= 'g070'")
            c.execute("UPDATE games SET home_score = 150, home_reb = 90, home_ast = 70 WHERE game_id >= 'g070'")
        second = run(wh)
        for key, model in first.models.items():
            assert model.booster.model_to_string() == second.models[key].booster.model_to_string()
        assert first.minutes_model.to_string() == second.minutes_model.to_string()
        for stat in ps.TARGETS:
            for name in ("lightgbm_l1_full", "lightgbm_l2_full", "lightgbm_l2_no_opponent",
                         f"{stat}_rate_l10_x_pred_minutes_lgbm"):
                assert preds(first, stat, "g070:s1", name) == preds(second, stat, "g070:s1", name)
            assert preds(second, stat, "g070:s1", "y") != preds(first, stat, "g070:s1", "y")


class TestMinutesChronology:
    def test_each_fold_is_projected_by_a_model_fitted_only_on_earlier_rows(self, wh, season):
        result = run(wh, season)
        embargo = dt.timedelta(days=CONFIG.baseline.embargo_days)
        assert result.folds
        for fold in result.folds:
            assert pf.parse_time(fold["fit_last_start"]) < pf.parse_time(fold["fold"]) - embargo
        rows = by_key(season)
        for key, p in result.oof.items():
            assert rows[key].sample.start >= pf.parse_time(p["fold"])

    def test_a_projection_is_reproduced_by_refitting_on_earlier_rows_only(self, wh, season):
        result = run(wh, season)
        data = data_of(season)
        fold = result.folds[-1]
        start = pf.parse_time(fold["fold"])
        fit_rows = [i for i in data["minutes"]["train"] if i.sample.start < start - dt.timedelta(days=1)]
        model, _ = pm.fit(fit_rows, result.minutes["params"], result.minutes["rounds"])
        key = next(k for k, p in result.oof.items() if p["fold"] == fold["fold"])
        assert model.predict([by_key(season)[key]])[0] == result.oof[key]["pred_minutes_lgbm"]

    def test_a_rows_own_minutes_do_not_change_its_projection(self, wh, season):
        result = run(wh, season)
        fold = result.folds[-1]["fold"]
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET minutes = 1 WHERE date_utc >= ? AND date_utc < ?",
                      (fold, "2026-01-01T12:00:00+00:00"))
        changed = ps.oof_projections(data_of(items(wh))["minutes"]["train"],
                                     [i for i in items(wh) if i.key in result.oof and result.oof[i.key]["fold"] == fold],
                                     result.minutes["params"], result.minutes["rounds"], CONFIG)[0]
        for key, p in changed.items():
            assert p["pred_minutes_lgbm"] == result.oof[key]["pred_minutes_lgbm"]

    def test_out_of_fold_projection_refuses_rows_after_training(self, season):
        data = data_of(season)
        with pytest.raises(pf.LeakageError):
            ps.oof_projections(data["minutes"]["train"], data["minutes"]["validation"], {}, 1, CONFIG)

    def test_rows_before_the_history_minimum_get_no_projection_and_do_not_train(self, wh, season):
        result = run(wh, season)
        first_fold = pf.parse_time(result.folds[0]["fold"])
        early = [i.key for i in data_of(season)["pts"]["train"] if i.sample.start < first_fold]
        assert early and not set(early) & set(result.oof)
        t = result.targets["pts"]["training"]
        assert t["without_projection"] == t["eligible"] - t["with_projection"] >= len(early)


class TestEligibilityAndIsolation:
    def test_a_missing_stat_is_excluded_only_from_its_own_target(self, wh, season):
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET ast = NULL WHERE game_id = 'g066' AND athlete_id = 's2'")
        result = run(wh)
        keys = lambda stat: {p["key"] for p in result.predictions if p["target"] == stat}
        assert "g066:s2" not in keys("ast") and "g066:s2" in keys("pts") and "g066:s2" in keys("reb")

    def test_validation_samples_are_the_step8b_ones_for_every_candidate(self, wh, season):
        result = run(wh, season)
        data = data_of(season)
        for stat in ps.TARGETS:
            assert [p["key"] for p in result.predictions if p["target"] == stat] == \
                [i.key for i in data[stat]["validation"]]
            assert len({m["n"] for m in result.targets[stat]["validation"].values()}) == 1
            assert result.split_manifest["test_keys_sha256"][stat] == pb.keys_digest(data[stat]["test"])

    def test_test_rows_are_never_read_and_validation_never_trains(self, wh, season, monkeypatch):
        data = data_of(season)
        test = set().union(*({i.key for i in data[t]["test"]} for t in ("minutes", *ps.TARGETS)))
        validation = set().union(*({i.key for i in data[t]["validation"]} for t in ("minutes", *ps.TARGETS)))
        read, trained = set(), set()
        real_pm, real_ps, real_fit, real_stat = pm.matrix, ps.stat_matrix, pm.fit, ps.fit_stat
        monkeypatch.setattr(pm, "matrix", lambda rows: (read.update(i.key for i in rows), real_pm(rows))[1])
        monkeypatch.setattr(ps, "stat_matrix", lambda rows, *a: (read.update(i.key for i in rows),
                                                                 real_ps(rows, *a))[1])
        monkeypatch.setattr(pm, "fit", lambda rows, *a, **k: (trained.update(i.key for i in rows),
                                                               real_fit(rows, *a, **k))[1])
        monkeypatch.setattr(ps, "fit_stat", lambda s, v, rows, *a, **k: (trained.update(i.key for i in rows),
                                                                          real_stat(s, v, rows, *a, **k))[1])
        result = ps.run(season, opponent(wh), CONFIG)
        assert test and not test & read
        assert trained and not validation & trained
        assert {p["split"] for p in result.predictions} == {"validation"}


class TestOpponent:
    def test_opponent_context_uses_only_finished_earlier_games(self, wh, season):
        before = of.context([by_key(season)["g070:s1"]], *opponent(wh))["g070:s1"]
        assert all(v is not None for v in before.values())
        with wh.transaction() as c:
            c.execute("UPDATE games SET home_score = 150, away_score = 150, home_reb = 90, away_reb = 90 "
                      "WHERE game_id >= 'g070'")
        assert of.context([by_key(items(wh))["g070:s1"]], *opponent(wh))["g070:s1"] == before

    def test_a_short_window_or_mismatched_opponent_is_missing(self, wh, season):
        games, fixtures = opponent(wh)
        early = by_key(season)["g005:s1"]
        assert set(of.context([early], games, fixtures)["g005:s1"].values()) == {None}
        item = by_key(season)["g070:s1"]
        o = item.verdict.observation
        assert set(of.features(item.sample, o.team_id, o.team_id, games, fixtures).values()) == {None}

    def test_names_are_allowlisted(self):
        of.assert_names_safe(of.FEATURES)
        for bad in ("opp_allowed_pts_l3", "home_score", "opp_spread"):
            with pytest.raises(pf.LeakageError):
                of.assert_names_safe([bad])


class TestReproducibility:
    def test_a_fixed_configuration_reproduces_models_and_metrics(self, wh, season):
        first, second = run(wh, season), run(wh, season)
        assert {k: m.booster.model_to_string() for k, m in first.models.items()} == \
            {k: m.booster.model_to_string() for k, m in second.models.items()}
        dump = lambda r: json.dumps([r.split_manifest, r.minutes, r.oof, r.folds, r.targets, r.predictions],
                                    sort_keys=True, default=str)
        assert dump(first) == dump(second)

    def test_a_saved_model_predicts_identically(self, wh, season):
        result = run(wh, season)
        data = data_of(season)
        extras = {**result.oof}
        model = result.models[("reb", "l2_no_opponent")]
        loaded = ps.StatModel.from_string("reb", "l2_no_opponent", model.booster.model_to_string())
        rows = [i for i in data["reb"]["train"] if i.key in result.oof]
        assert np.array_equal(loaded.predict(rows, extras), model.predict(rows, extras))
        assert np.all(loaded.predict(rows, extras) >= 0)


class TestScriptAndEnvironment:
    def test_the_script_refuses_a_warehouse_that_fails_integrity(self, wh, tmp_path):
        long_season(wh)
        wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        wh.close()
        with pytest.raises(SystemExit, match="integrity"):
            script.run(tmp_path / "w.sqlite", tmp_path / "out", CONFIG, manifest(), [], None, None)
        assert not (tmp_path / "out").exists()

    def test_upstream_splits_must_match_step8b(self, tmp_path):
        (tmp_path / "split_manifest.json").write_text(json.dumps(
            {"warehouse_sqlite_sha256": "w", "eligible": {"pts": {"train": 1}}, "test_keys_sha256": {"pts": "x"}}))
        (tmp_path / "feature_schema.json").write_text("{}")
        ok = script.check_upstream(tmp_path, None, "w", {"eligible": {"pts": {"train": 1}},
                                                         "test_keys_sha256": {"pts": "x"}})
        assert ok["step8b"]["matches"]
        with pytest.raises(SystemExit, match="do not match Step 8B"):
            script.check_upstream(tmp_path, None, "w", {"eligible": {"pts": {"train": 2}},
                                                        "test_keys_sha256": {"pts": "x"}})

    def test_the_research_job_fails_rather_than_skips_without_lightgbm(self, monkeypatch):
        monkeypatch.setenv(ENV, "1")
        monkeypatch.setitem(sys.modules, "lightgbm", None)
        with pytest.raises(ImportError):
            require_lightgbm()
        monkeypatch.delenv(ENV)
        with pytest.raises(pytest.skip.Exception):
            require_lightgbm()


class TestLossFamilies:
    def test_l1_and_l2_are_tuned_separately_on_their_own_metric(self, wh, season):
        result = run(wh, season)
        for stat in ps.TARGETS:
            rep = result.targets[stat]
            assert set(rep["variants"]) == set(ps.VARIANTS)
            for variant, d in rep["variants"].items():
                loss, inp = ps.parse_variant(variant)
                objective, metric = ps.LOSSES[loss]
                tuning = d["tuning"]
                assert {t["params"]["objective"] for t in tuning["trials"]} == {objective}
                assert tuning["criterion"] == f"lowest inner-holdout {metric.upper()}"
                assert tuning["chosen"] == min(tuning["trials"], key=lambda t: t["inner_holdout"][metric])
                assert d["inputs"] == list(ps.inputs(stat, inp))
            for loss in ps.LOSSES:
                d = rep["losses"][loss]
                assert d["minutes_projection_contribution"] and d["opponent_contribution"]
            assert rep["l1_minus_l2"]["games"] > 0

    def test_baselines_and_models_share_samples_and_the_strongest_is_a_baseline(self, wh, season):
        result = run(wh, season)
        for stat in ps.TARGETS:
            rep = result.targets[stat]
            assert len({m["n"] for m in rep["validation"].values()}) == 1
            for metric, name in rep["strongest_baseline"].items():
                assert not name.startswith("lightgbm_")
                assert rep["validation"][name][metric] == min(rep["validation"][b][metric] for b in rep["baselines"])

    def test_an_unknown_variant_or_input_set_is_refused(self):
        for bad in ("l3_full", "l1_everything", "full"):
            with pytest.raises(ValueError):
                ps.parse_variant(bad)
        with pytest.raises(ValueError):
            ps.inputs("pts", "full_with_everything")


class TestOpponentCutoff:
    def test_values_are_the_mean_of_the_ten_games_before_the_target(self, wh, season):
        item = by_key(season)["g070:s1"]
        got = of.context([item], *opponent(wh))["g070:s1"]
        rows = wh.conn.execute("SELECT home_score, home_reb, home_ast FROM games WHERE game_id >= 'g060' "
                               "AND game_id < 'g070' AND game_id NOT LIKE 'gx%' ORDER BY game_id").fetchall()
        assert len(rows) == 10                         # team 2 is the away side; it allowed the home totals
        assert got == {"opp_allowed_pts_l10": sum(r[0] for r in rows) / 10,
                       "opp_allowed_reb_l10": sum(r[1] for r in rows) / 10,
                       "opp_allowed_ast_l10": sum(r[2] for r in rows) / 10}

    def test_a_game_inside_the_postgame_lag_is_not_read_and_one_before_it_is(self, wh, season):
        games, fixtures = opponent(wh)
        item = by_key(season)["g070:s1"]
        o = item.verdict.observation
        base_features = of.features(item.sample, o.team_id, o.opponent_team_id, games, fixtures)
        def with_game(hours_before):
            g = of.TeamGame("gx", o.opponent_team_id, item.sample.cutoff - dt.timedelta(hours=hours_before),
                            {"pts": 500.0, "reb": 500.0, "ast": 500.0})
            extended = {**games, o.opponent_team_id: sorted(games[o.opponent_team_id] + [g],
                                                            key=lambda x: (x.start, x.game_id))}
            return of.features(item.sample, o.team_id, o.opponent_team_id, extended, fixtures)
        assert with_game(2) == base_features                    # still in progress at the cutoff
        assert with_game(-24) == base_features                  # after the target: hindsight
        assert with_game(5)["opp_allowed_pts_l10"] > base_features["opp_allowed_pts_l10"]

    def test_the_target_games_own_box_score_is_never_read(self, wh, season):
        games, fixtures = opponent(wh)
        item = by_key(season)["g070:s1"]
        o = item.verdict.observation
        # Even with a cutoff after the target game finished, its own totals are excluded.
        late = pf.Sample(item.sample.game_id, item.sample.athlete_id, item.sample.start,
                         item.sample.start + pf.POSTGAME_LAG + dt.timedelta(hours=1))
        before = of.features(late, o.team_id, o.opponent_team_id, games, fixtures)
        inflated = {**games, o.opponent_team_id: [
            of.TeamGame(g.game_id, g.team_id, g.start, {"pts": 900.0, "reb": 900.0, "ast": 900.0})
            if g.game_id == item.sample.game_id else g for g in games[o.opponent_team_id]]}
        assert any(g.game_id == item.sample.game_id for g in games[o.opponent_team_id])
        assert of.features(late, o.team_id, o.opponent_team_id, inflated, fixtures) == before
