"""Step 8D.3F prospective protocol: deterministic, synthetic-data-only tests (no warehouse, no network)."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from backend.scripts import research_prospective_protocol as script
from backend.services.research import prospective_protocol as pp

T0 = datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc)   # synthetic scheduled tip-off
STORED = script.DEFAULT_OUT


def iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


@pytest.fixture(scope="module")
def protocol():
    return script.build()


# --------------------------------------------------------------------------- protocol document


class TestProtocol:
    def test_valid_and_hash_matches_stored(self, protocol):
        assert pp.validate_protocol(protocol) == []
        stored = json.loads((STORED / "protocol.json").read_text())
        assert stored == protocol
        assert pp.protocol_sha256(stored) == (STORED / "PROTOCOL_SHA256").read_text().strip()

    def test_hash_is_order_independent_and_change_sensitive(self, protocol):
        shuffled = json.loads(json.dumps(protocol, sort_keys=False))
        assert pp.protocol_sha256(dict(reversed(list(shuffled.items())))) == pp.protocol_sha256(protocol)
        changed = copy.deepcopy(protocol)
        changed["sample"]["target_observations"] = 3999
        assert pp.protocol_sha256(changed) != pp.protocol_sha256(protocol)
        assert "sample" in pp.validate_protocol(changed)

    def test_frozen_inputs_pin_protocol_v2_models(self, protocol):
        v2 = json.loads(script.PROTOCOL_V2.read_text())
        fi = protocol["frozen_inputs"]
        assert fi["model_files_sha256"] == v2["frozen_inputs"]["model_files_sha256"]
        assert fi["protocol_v2_sha256"] == script.sha(script.PROTOCOL_V2)
        assert set(fi["feature_schemas_sha256"]) == {"8b", "8c1", "8c2", "8c3"}

    def test_8d1_protocol_and_verdict_untouched(self):
        v2 = json.loads(script.PROTOCOL_V2.read_text())
        assert v2["version"] == "step8d-protocol-2"
        dec = json.loads((script.R / "player_pipeline/step8d1-8d54345b/decision.json").read_text())
        assert dec["verdict"] == "INCONCLUSIVE"

    @pytest.mark.parametrize("path,value,err", [
        (("frozen_inputs", "model_files_sha256"), {}, "frozen_inputs.model_files_sha256"),
        (("windows", "primary"), "T-30", "windows"),
        (("outcomes", "settle_delay_hours"), 12, "outcomes.settle_delay_hours"),
        (("decision", "GO"), [], "decision.GO"),
        (("version",), "prospective-protocol-0", "version"),
    ])
    def test_invalid_documents_are_rejected(self, protocol, path, value, err):
        p = copy.deepcopy(protocol)
        node = p
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = value
        assert err in pp.validate_protocol(p)

    def test_bad_interval_offsets_rejected(self, protocol):
        p = copy.deepcopy(protocol)
        p["frozen_inputs"]["interval_offsets"]["pts"]["0.8"] = [1.0, 2.0]
        assert "frozen_inputs.interval_offsets.pts.0.8" in pp.validate_protocol(p)


# --------------------------------------------------------------------------- timing


def record(created=T0 - timedelta(minutes=89), inferred=T0 - timedelta(minutes=89, seconds=5), **over):
    r = {"record_created_at_utc": iso(created), "inferred_at_utc": iso(inferred),
         "history_usable_until_utc": iso(T0 - timedelta(hours=4)),
         "runtime": {"warehouse_latest_fetched_at": iso(T0 - timedelta(hours=10))},
         "provenance": {"mode": "pregame", "authentic_pregame": True}}
    r.update(over)
    return r


def snapshot(captured=T0 - timedelta(minutes=90), source=T0 - timedelta(minutes=91)):
    return {"captured_at_utc": iso(captured),
            "sources": {"roster:1": {"retrieved_at": iso(source)}, "injuries": {"retrieved_at": iso(source)}}}


class TestTiming:
    def test_clean_record_passes(self):
        assert pp.timing_violations(record(), snapshot(), T0) == []

    def test_missing_creation_time_fails_closed(self):
        r = record()
        del r["record_created_at_utc"]
        assert pp.timing_violations(r, snapshot(), T0) == ["record_created_at_missing"]

    def test_source_after_creation(self):
        v = pp.timing_violations(record(), snapshot(source=T0 - timedelta(minutes=80)), T0)
        assert "source:roster:1:not_before_record_creation" in v

    def test_inference_equal_to_creation_is_rejected(self):
        t = T0 - timedelta(minutes=60)
        assert "inference:not_before_record_creation" in pp.timing_violations(record(created=t, inferred=t), snapshot(), T0)

    def test_record_after_actual_tipoff(self):
        early = pp.actual_tipoff(iso(T0), iso(T0 - timedelta(minutes=95)))   # game started early
        v = pp.timing_violations(record(), snapshot(), early)
        assert "record_created_not_before_tipoff" in v and "snapshot_captured:not_before_tipoff" in v

    def test_feature_timestamp_after_creation(self):
        r = record(runtime={"warehouse_latest_fetched_at": iso(T0 - timedelta(minutes=10))})
        assert "feature_warehouse_latest_fetched_at:not_before_record_creation" in pp.timing_violations(r, snapshot(), T0)

    def test_missing_feature_timestamp_fails(self):
        r = record(runtime={})
        assert "feature_warehouse_latest_fetched_at:missing" in pp.timing_violations(r, snapshot(), T0)

    def test_topup_sources_are_checked(self):
        r = record(runtime={"warehouse_latest_fetched_at": iso(T0 - timedelta(hours=10)),
                            "topup": {"sources": {"401": {"retrieved_at": iso(T0 + timedelta(minutes=1))}}}})
        v = pp.timing_violations(r, snapshot(), T0)
        assert "topup_source:401:not_before_tipoff" in v

    def test_naive_timestamp_rejected(self):
        with pytest.raises(ValueError):
            pp.parse("2026-12-01T00:00:00")

    @pytest.mark.parametrize("window,offset,ok", [
        ("T-90", 90, True), ("T-90", 101, False), ("T-90", 81, True), ("T-30", 30, True), ("T-30", 19, False)])
    def test_window_tolerance(self, window, offset, ok):
        assert pp.window_ok(window, T0, T0 - timedelta(minutes=offset)) is ok


# --------------------------------------------------------------------------- outcomes


END = iso(T0 + timedelta(hours=2, minutes=20))
AFTER = T0 + timedelta(hours=27)


def ev(**kw):
    base = dict(game_status="final", game_end_utc=END, team_box_complete=True, box_row=None, official_inactive=None)
    base.update(kw)
    return pp.Evidence(**base)


class TestOutcomes:
    def test_absent_from_box_score_is_unknown_not_dnp(self):
        assert pp.label(ev(), AFTER) == "unknown"
        assert pp.label(ev(official_inactive=False), AFTER) == "unknown"

    def test_authoritative_dnp(self):
        assert pp.label(ev(official_inactive=True), AFTER) == "dnp"
        assert pp.label(ev(box_row={"minutes": 0, "did_not_play": True}), AFTER) == "dnp"

    def test_played_including_verified_zero(self):
        assert pp.label(ev(box_row={"minutes": 31.5, "did_not_play": False}), AFTER) == "played"
        assert pp.label(ev(box_row={"minutes": 0, "did_not_play": False}), AFTER) == "played"

    def test_incomplete_team_box_never_yields_dnp(self):
        assert pp.label(ev(team_box_complete=False, official_inactive=True), AFTER) == "unknown"

    def test_settle_delay(self):
        assert pp.label(ev(box_row={"minutes": 20}), T0 + timedelta(hours=25)) == "pending"
        assert pp.label(ev(box_row={"minutes": 20}), pp.parse(END) + timedelta(hours=24)) == "played"
        assert pp.label(ev(game_status="in_progress"), AFTER) == "pending"

    @pytest.mark.parametrize("status", ["postponed", "cancelled", "suspended"])
    def test_postponed(self, status):
        assert pp.label(ev(game_status=status, box_row={"minutes": 10}), AFTER) == "excluded_postponed"

    def test_outcome_record_is_separate_and_settled(self):
        labels = {"1": {"label": "played", "minutes": 30, "pts": 12}}
        rec = pp.outcome_record("401", END, AFTER, labels, ["b" * 64, "a" * 64], {"summary": {"sha256": "c" * 64}})
        assert rec["prediction_record_sha256"] == ["a" * 64, "b" * 64]
        assert pp.outcome_record("401", END, AFTER, labels, ["a" * 64, "b" * 64],
                                 {"summary": {"sha256": "c" * 64}})["outcome_sha256"] == rec["outcome_sha256"]
        with pytest.raises(ValueError, match="settle"):
            pp.outcome_record("401", END, T0 + timedelta(hours=10), labels, [], {})
        with pytest.raises(ValueError, match="prediction fields"):
            pp.outcome_record("401", END, AFTER, {"1": {"label": "played", "participation_probability": 0.9}}, [], {})
        with pytest.raises(ValueError, match="bad label"):
            pp.outcome_record("401", END, AFTER, {"1": {"label": "absent"}}, [], {})


# --------------------------------------------------------------------------- populations


class TestPopulations:
    player = {"status": "predicted", "abstention_reasons": []}

    def test_eligible(self):
        assert pp.candidate_eligible(self.player, record(), [], "played") == (True, "eligible")

    @pytest.mark.parametrize("player,rec,timing,lab,why", [
        ({"status": "predicted", "abstention_reasons": ["team_membership_unverified"]}, record(), [], "played", "not_verified_roster"),
        ({"status": "predicted"}, record(provenance={"mode": "offline_replay", "authentic_pregame": False}), [], "played", "not_authentic_pregame"),
        ({"status": "predicted"}, record(), ["x"], "played", "timing_violation"),
        ({"status": "predicted"}, record(), [], "unknown", "outcome_unknown"),
        ({"status": "predicted"}, record(), [], "pending", "outcome_pending"),
        ({"status": "abstained"}, record(), [], "played", "abstained"),
    ])
    def test_ineligible(self, player, rec, timing, lab, why):
        assert pp.candidate_eligible(player, rec, timing, lab) == (False, why)

    def test_paired_population_identical(self):
        a = {("g", "1", "T-90"): 0.9, ("g", "2", "T-90"): 0.4, ("g", "3", "T-90"): None}
        b = {("g", "1", "T-90"): 0.8, ("g", "2", "T-90"): 0.5, ("g", "3", "T-90"): float("nan")}
        assert pp.paired_keys(a, b) == [("g", "1", "T-90"), ("g", "2", "T-90")]

    def test_paired_population_mismatch_raises(self):
        with pytest.raises(pp.PopulationMismatch, match="1 challenger-only"):
            pp.paired_keys({("g", "1", "T-90"): 1.0, ("g", "2", "T-90"): 2.0}, {("g", "1", "T-90"): 1.0})


# --------------------------------------------------------------------------- metrics and decision


def synthetic(n_games=300, per=12, seed=1):
    rng = np.random.default_rng(seed)
    games = np.repeat([f"g{i}" for i in range(n_games)], per)
    truth = rng.uniform(0.2, 0.95, len(games))
    y = (rng.uniform(size=len(games)) < truth).astype(float)
    return games, y, truth


class TestMetrics:
    def test_bootstrap_detects_better_and_is_deterministic(self):
        games, y, truth = synthetic()
        good = pp.log_loss(y, truth)
        bad = pp.log_loss(y, np.clip(truth + 0.25, 0, 1))
        r1 = pp.paired_bootstrap(games, good, bad, reps=500)
        assert r1["state"] == "better" and r1 == pp.paired_bootstrap(games, good, bad, reps=500)
        assert pp.paired_bootstrap(games, bad, good, reps=500)["state"] == "worse"
        assert pp.paired_bootstrap(games, good, good, reps=200)["state"] == "not_shown"

    def test_rmse_bootstrap(self):
        games = np.repeat(["a", "b", "c", "d"], 3)
        se_a, se_b = np.full(12, 4.0), np.full(12, 9.0)
        r = pp.paired_bootstrap(games, se_a, se_b, root=True, reps=50)
        assert r["point"] == pytest.approx(-1.0) and r["ci95"] == pytest.approx([-1.0, -1.0])

    def test_ece_and_decile_gap(self):
        games, y, truth = synthetic(n_games=2000, per=5)
        assert pp.ece(y, truth) < 0.02 and pp.ece(y, np.clip(truth + 0.2, 0, 1)) > 0.1
        yy = np.arange(100, dtype=float)
        assert pp.decile_gap(yy, yy) == 0 and pp.decile_gap(yy, yy + 10) == pytest.approx(10 / yy.mean())

    def test_coverage(self):
        y = np.array([0.0, 1.0, 2.0, 3.0])
        assert pp.coverage(y, np.array([0.0, 0.0, 0.0, 0.0]), [-1.0, 1.0]) == 0.5

    def test_sample_and_stopping(self):
        assert not pp.sample_met(41, 5000) and not pp.sample_met(60, 3999) and pp.sample_met(42, 4000)
        assert not pp.analysis_due(50, 3000) and pp.analysis_due(84, 100)


def good_eval(**over):
    e = pp.Evaluation(gates={"capture_rate": True, "timing": True, "paired_populations": True, "hashes": True},
                      sample_met=True, participation_log_loss="better",
                      unconditional_rmse={s: "better" for s in pp.STATS}, participation_ece=0.01,
                      decile_gaps={s: 0.05 for s in pp.STATS}, subgroup_degradation={"pts|home": 0.0},
                      coverage_80={s: 0.8 for s in pp.STATS})
    for k, v in over.items():
        setattr(e, k, v)
    return e


class TestDecision:
    def test_go(self):
        assert pp.decide(good_eval())["verdict"] == "GO"

    def test_gate_failure_is_no_go(self):
        assert pp.decide(good_eval(gates={"capture_rate": False}))["verdict"] == "NO_GO"

    def test_worse_endpoint_is_no_go(self):
        assert pp.decide(good_eval(unconditional_rmse={"minutes": "worse", "pts": "better", "reb": "better",
                                                       "ast": "better"}))["verdict"] == "NO_GO"

    def test_log_loss_not_shown_is_no_go(self):
        assert pp.decide(good_eval(participation_log_loss="not_shown"))["verdict"] == "NO_GO"

    @pytest.mark.parametrize("over", [
        {"sample_met": False},
        {"unconditional_rmse": {"minutes": "not_shown", "pts": "not_shown", "reb": "better", "ast": "better"}},
        {"participation_ece": 0.031},
        {"decile_gaps": {"pts": 0.11}},
        {"subgroup_degradation": {"reb|back_to_back": 0.06}},
        {"coverage_80": {"pts": 0.76}},
    ])
    def test_inconclusive(self, over):
        assert pp.decide(good_eval(**over))["verdict"] == "INCONCLUSIVE"

    def test_three_of_four_better_is_enough(self):
        assert pp.decide(good_eval(unconditional_rmse={"minutes": "not_shown", "pts": "better", "reb": "better",
                                                       "ast": "better"}))["verdict"] == "GO"


class TestMonitoring:
    def test_healthy(self):
        assert pp.monitor({"eligible_game_windows": 20, "captured_game_windows": 20}) == []

    def test_low_capture_and_failures_alert(self):
        a = pp.monitor({"eligible_game_windows": 20, "captured_game_windows": 18, "incomplete_rosters": 1,
                        "stale_history_teams": 2, "quarantined_games": 1, "source_failures": 3})
        assert len(a) == 5 and a[0].startswith("capture_rate")

    def test_timing_or_hash_halts(self):
        assert "HALT: stop the run until reviewed" in pp.monitor({"hash_mismatches": 1})
        assert "HALT: stop the run until reviewed" in pp.monitor({"timing_violations": 2})
