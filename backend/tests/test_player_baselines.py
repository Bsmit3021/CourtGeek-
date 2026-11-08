"""Step 8B baselines: splits, leakage, exclusions, probabilities, reproducibility.

Built on small `tmp_path` warehouses through the real eligibility and feature
pipeline (helpers shared with test_player_eligibility), so nothing here can
pass by bypassing a safeguard.
"""
from __future__ import annotations

import datetime as dt
import json
import math

import numpy as np
import pytest

from backend.scripts import research_player_baselines as script
from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.tests.test_player_eligibility import (  # noqa: F401  (wh is a fixture)
    all_reconcile, balanced_game, evaluate, manifest, row, team, wh,
)

CONFIG = pb.Config(train_end="2026-01-16T12:00:00+00:00", validation_end="2026-01-24T12:00:00+00:00")


def season(wh, days=31, doc=None):
    """Three athletes on one team: a starter, a reserve who often sits, a bench player."""
    a, b = team(wh, "1"), team(wh, "2")
    for d in range(1, days + 1):
        gid = f"g{d:02d}"
        balanced_game(wh, gid, f"2026-01-{d:02d}", a, b)
        row(wh, gid, "star", a, b, minutes=30.0 + d % 5, pts=20.0 + d % 7, reb=6.0 + d % 3, ast=4.0 + d % 4)
        row(wh, gid, "reserve", a, b, dnp=int(d % 3 == 0), minutes=12.0 + d % 4, pts=4.0 + d % 3, reb=2.0, ast=1.0)
        row(wh, gid, "bench", a, b, minutes=20.0 + d % 6, pts=8.0 + d % 5, reb=4.0 + d % 2, ast=2.0)
    return a, b


def items(wh, doc=None, specs=()):
    verdicts, obs, ctx = evaluate(wh, doc, specs, reconcile=all_reconcile)
    home = {r[0]: r[1] for r in wh.conn.execute("SELECT game_id, home_team_id FROM games")}
    samples = pf.build_features(list(verdicts.values()), home, pe.unknown_appearances(obs, ctx))
    return pb.build_items(list(verdicts.values()), samples)


def by_key(rows):
    return {i.key: i for i in rows}


class TestSplits:
    def test_whole_games_stay_together_with_the_one_day_embargo(self, wh):
        season(wh)
        parts = pb.split(items(wh), CONFIG)
        games = {n: {i.sample.game_id for i in rows} for n, rows in parts.items()}
        assert not (games["train"] & games["validation"] or games["validation"] & games["test"])
        for g in set().union(*games.values()):
            assert sum(g in s for s in games.values()) == 1
        assert max(i.sample.start for i in parts["train"]) < pf.parse_time(CONFIG.train_end)
        assert min(i.sample.start for i in parts["validation"]) >= pf.parse_time(CONFIG.train_end) + dt.timedelta(days=1)
        assert min(i.sample.start for i in parts["test"]) >= pf.parse_time(CONFIG.validation_end) + dt.timedelta(days=1)
        assert {"g17", "g25"}.isdisjoint(set().union(*games.values()))   # inside the embargo

    def test_the_test_set_is_frozen_before_any_fit(self, wh):
        season(wh)
        order = []
        result = pb.run(items(wh), CONFIG, on_frozen=lambda m: order.append(("frozen", m)),
                        on_selected=lambda s: order.append(("selected", s)))
        assert [o[0] for o in order] == ["frozen", "selected"]
        frozen = order[0][1]["test_keys_sha256"]
        data = pb.datasets(pb.split(items(wh), CONFIG))
        assert frozen == {t: pb.keys_digest(d["test"]) for t, d in data.items()}
        assert all(len(m) == 1 for m in result.metrics["test_selected_only"].values())   # selected only


class TestLeakage:
    def test_target_and_future_rows_never_change_a_prediction(self, wh):
        season(wh)
        before = by_key(items(wh))["g20:star"]
        cands = {**pb.minutes_candidates(), **pb.stat_candidates("pts", pb.minutes_candidates()["minutes_l5"])}
        expected = {n: fn(before) for n, fn in cands.items()}
        row_before = pb.logistic_row(before, 1.0)
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET minutes = 48, pts = 80, reb = 30, ast = 25 "
                      "WHERE game_id >= 'g20'")
        after = by_key(items(wh))["g20:star"]
        assert {n: fn(after) for n, fn in cands.items()} == expected
        assert pb.logistic_row(after, 1.0) == row_before
        assert after.y("minutes") == 48.0                 # the target moved; the prediction did not

    def test_rate_times_minutes_reads_predicted_not_actual_minutes(self, wh):
        season(wh)
        item = by_key(items(wh))["g20:star"]
        fixed = pb.stat_candidates("pts", lambda i: 10.0)["pts_rate_l10_x_minutes"](item)
        rate = item.sample.features["pts_l10_mean"] / item.sample.features["minutes_l10_mean"]
        assert fixed == pytest.approx(rate * 10.0)

    def test_logistic_inputs_are_approved_pregame_features(self, wh):
        season(wh)
        names = set(by_key(items(wh))["g20:star"].sample.features)
        pf.assert_feature_names_safe(names)
        assert {"listed_last_10", "dnp_last_10_team_games", "minutes_l3_mean", "minutes_l10_mean",
                "rest_days", "is_home", "season_type", "team_changed_l10", "games_with_team"} <= names


class TestEligibility:
    def test_dnp_is_a_participation_zero_and_not_a_value_sample(self, wh):
        season(wh)
        data = pb.datasets(pb.split(items(wh), CONFIG))
        dnp = [i for i in data["participation"]["validation"] if i.verdict.observation.did_not_play]
        assert dnp and all(i.y("participation") == 0.0 for i in dnp)
        assert not any(i.verdict.observation.did_not_play for t in pb.VALUE_TARGETS
                       for rows in data[t].values() for i in rows)

    def test_a_verified_zero_minute_appearance_is_a_zero_target(self, wh):
        season(wh)
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET minutes = 0, pts = 0, reb = 0, ast = 0, "
                      "source_hash = 'hz' WHERE game_id = 'g20' AND athlete_id = 'bench'")
        rows = by_key(items(wh, manifest(zero=["g20:bench:hz"])))
        assert pb.eligible(rows["g20:bench"], "minutes") and rows["g20:bench"].y("minutes") == 0.0
        unverified = by_key(items(wh, manifest()))
        assert not pb.eligible(unverified["g20:bench"], "minutes")

    def test_a_missing_stat_excludes_only_that_target(self, wh):
        season(wh)
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET ast = NULL WHERE game_id = 'g20' AND athlete_id = 'star'")
        item = by_key(items(wh))["g20:star"]
        assert not pb.eligible(item, "ast")
        assert all(pb.eligible(item, t) for t in ("participation", "minutes", "pts", "reb"))

    def test_invalid_windows_are_excluded(self, wh):
        season(wh)
        with wh.transaction() as c:
            c.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g18'")
        doc = manifest(unavailable=[{"game_id": "g18", "season": 2026, "season_type": 2}])
        item = by_key(items(wh, doc))["g20:star"]
        assert pe.FEATURE_HISTORY_GAP in item.sample.window_reasons[10]
        assert not pb.eligible(item, "participation") and not pb.eligible(item, "pts")

    def test_short_history_allows_participation_but_not_value_targets(self, wh):
        season(wh)
        item = by_key(items(wh))["g05:star"]
        assert item.sample.window_reasons[10] == [pe.INSUFFICIENT_HISTORY]
        assert pb.eligible(item, "participation") and not pb.eligible(item, "minutes")

    def test_pending_correction_and_open_exceptions_are_preserved(self, wh):
        season(wh)
        spec = {"allowlist": [{"game_id": "g20", "athlete_id": "star", "before_hash": "h-g20-star"}]}
        rows = by_key(items(wh, specs=[spec]))
        assert not pb.eligible(rows["g20:star"], "pts")
        assert not pb.eligible(rows["g22:star"], "pts")          # its L10 window holds the bad row
        assert pb.eligible(rows["g20:star"], "participation")


class TestProbabilities:
    def test_frequency_is_smoothed_inside_zero_and_one(self):
        class F:
            def __init__(self, listed, dnp):
                self.sample = type("S", (), {"features": {"listed_last_10": listed, "dnp_last_10_team_games": dnp}})
        for listed in range(0, 11):
            for dnp in range(0, listed + 1):
                assert 0 < pb.frequency(F(listed, dnp), 1.0) < 1

    def test_metrics_on_a_hand_computed_example(self):
        y, p = np.array([0.0, 1, 1, 0]), np.array([0.1, 0.9, 0.8, 0.3])
        m = pb.classification_metrics(y, p, 10)
        assert m["brier"] == pytest.approx(0.0375)
        assert m["log_loss"] == pytest.approx(-(math.log(0.9) + math.log(0.9) + math.log(0.8) + math.log(0.7)) / 4)
        assert m["calibration"]["ece"] == pytest.approx(0.175)
        assert sum(b["n"] for b in m["calibration"]["bins"]) == 4

    @pytest.mark.parametrize("bad", [[0.0, 0.5], [0.5, 1.0], [0.5, float("nan")]])
    def test_probabilities_must_be_strictly_inside_zero_and_one(self, bad):
        with pytest.raises(ValueError):
            pb.classification_metrics(np.array([0.0, 1.0]), np.array(bad), 10)

    def test_logistic_is_bounded_and_learns_direction(self):
        rng = np.random.default_rng(7)
        x = rng.normal(size=400)
        y = (x + rng.normal(scale=0.5, size=400) > 0).astype(float)
        rows = [[v] + [0.0] * (len(pb.LOGISTIC_INPUTS) - 1) for v in x]
        model = pb.fit_logistic(rows, y, 1.0, 100)
        p = model.predict([[v] + [0.0] * (len(pb.LOGISTIC_INPUTS) - 1) for v in (-50.0, 0.0, 50.0)])
        assert np.all((p > 0) & (p < 1)) and p[0] < p[1] < p[2]

    def test_regression_metrics(self):
        m = pb.regression_metrics(np.array([0.0, 10.0]), np.array([1.0, 7.0]))
        assert m == {"n": 2, "mae": 2.0, "rmse": pytest.approx(math.sqrt(5.0)), "bias": -1.0}


class TestReproducibility:
    def test_a_fixed_configuration_reproduces_everything(self, wh):
        season(wh)
        first, second = pb.run(items(wh), CONFIG), pb.run(items(wh), CONFIG)
        dump = lambda r: json.dumps([r.split_manifest, r.selection, r.metrics, r.predictions, r.logistic],
                                    sort_keys=True, default=str)
        assert dump(first) == dump(second)

    def test_comparisons_use_identical_samples_within_a_target(self, wh):
        season(wh)
        result = pb.run(items(wh), CONFIG)
        for target, scored in result.metrics["validation"].items():
            assert len({m["n"] for m in scored.values()}) == 1

    def test_the_script_refuses_a_warehouse_that_fails_integrity(self, wh, tmp_path):
        season(wh)
        wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        wh.close()
        with pytest.raises(SystemExit, match="integrity"):
            script.run(tmp_path / "w.sqlite", tmp_path / "out", CONFIG, manifest(), [])
        assert not (tmp_path / "out" / "metrics.json").exists()
