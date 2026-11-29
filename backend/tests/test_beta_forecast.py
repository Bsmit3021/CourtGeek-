"""Beta Forecast Lab: gate, timing labels and artifact. Deterministic, offline, synthetic."""
from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

import pytest

from backend.services.research import beta_forecast as bf
from backend.services.research import forecast_quarantine as fq

TIP = dt.datetime(2026, 11, 14, 1, 0, tzinfo=dt.timezone.utc)


@dataclass
class Finding:
    game_id: str
    team_espn_id: str
    classification: str
    differences: Dict[str, Dict[str, float]]
    reason: Optional[str] = None


def validation(failures=None, findings=None, **other):
    base = {"integrity_failures": list(failures or []), "new_unverified_zero_minute": [],
            "foreign_key_violations": [], "duplicate_games": [], "duplicate_player_rows": [],
            "identity_problems": [], "leakage": [], "ok": not failures,
            "team_game_findings": list(findings or [])}
    base.update(other)
    return base


REB = Finding("g1", "1", "unexplained", {"reb": {"players": 40, "team": 41}})


class TestResearchGate:
    def test_clean_warehouse_permitted(self):
        d = bf.research_gate(validation(), fq.Quarantine())
        assert d["permitted"] and d["failing_checks"] == []

    def test_covered_reconciliation_failure_permitted(self):
        v = validation(["team_rebounds_assists: 1 unexplained ..."], [REB])
        d = bf.research_gate(v, fq.from_findings([REB]))
        assert d["permitted"] and d["quarantined_triples"] == 1 and d["uncovered_findings"] == []
        assert d["original_validator_verdict"] is False          # the validator still says no
        assert "protocol-1" in d["basis"]

    def test_uncovered_finding_refused(self):
        v = validation(["team_rebounds_assists: 1 unexplained ..."], [REB])
        with pytest.raises(bf.GateRefused, match="not covered"):
            bf.research_gate(v, fq.Quarantine())

    def test_unrelated_integrity_failure_refused(self):
        v = validation(["duplicate_player_rows: 2 found", "team_rebounds_assists: 1 unexplained"], [REB])
        with pytest.raises(bf.GateRefused, match="outside the reconciliation checks"):
            bf.research_gate(v, fq.from_findings([REB]))

    @pytest.mark.parametrize("key", ["foreign_key_violations", "duplicate_games", "duplicate_player_rows",
                                     "identity_problems", "leakage", "new_unverified_zero_minute"])
    def test_any_other_validator_finding_refuses(self, key):
        v = validation(["team_rebounds_assists: 1 unexplained"], [REB], **{key: ["something"]})
        with pytest.raises(bf.GateRefused, match="unrelated validator findings"):
            bf.research_gate(v, fq.from_findings([REB]))

    def test_unsuppressible_stat_refused(self):
        f = Finding("g1", "1", "unexplained", {"minutes": {"players": 240, "team": 241}})
        v = validation(["team_minutes: 1 unexplained"], [f])
        with pytest.raises(bf.GateRefused, match="cannot suppress"):
            bf.research_gate(v, fq.from_findings([f]))


class TestTiming:
    def test_before_tipoff_is_pregame(self):
        t = bf.issuance(TIP, TIP - dt.timedelta(minutes=47, seconds=30))
        assert t["mode"] == "pregame" and t["authentic_pregame"] is True
        assert t["minutes_before_tipoff"] == 47.5 and t["minutes_after_tipoff"] is None and t["note"] is None

    def test_after_tipoff_is_never_called_pregame(self):
        t = bf.issuance(TIP, TIP + dt.timedelta(minutes=12, seconds=30))
        assert t["mode"] == "late_issued_historical_data_estimate" and t["authentic_pregame"] is False
        assert t["minutes_after_tipoff"] == 12.5 and t["minutes_before_tipoff"] is None
        assert "not a pregame forecast" in t["note"] and "not a live forecast" in t["note"]

    def test_exactly_at_tipoff_is_late(self):
        assert bf.issuance(TIP, TIP)["mode"] == "late_issued_historical_data_estimate"


def game(mode="pregame", pts=20.0, reason=None):
    issued = TIP - dt.timedelta(minutes=30) if mode == "pregame" else TIP + dt.timedelta(minutes=5)
    return {"game_id": "401", "fixture": "AAA @ BBB", "home": "BBB", "away": "AAA",
            "tipoff_utc": "2026-11-14T01:00:00Z", "freshness": {"AAA": "usable", "BBB": "usable"},
            "timing": bf.issuance(TIP, issued),
            "players": [{"athlete_id": "a1", "name": "Synthetic One", "team": "AAA", "opponent": "BBB",
                         "participation": 0.9, "minutes": bf.stat_cell(30.0, None),
                         "stats": {s: bf.stat_cell(pts if s == "pts" else 5.0, reason) for s in bf.STATS},
                         "baseline_8b": {"pts": 19.0}, "reasons": []}]}


def doc(**kw):
    return bf.build(games=[game(**kw)], issued_at=TIP - dt.timedelta(minutes=30),
                    warehouse_sha256="w" * 64,
                    model_provenance={"inference_version": "test"},
                    gate={"permitted": True}, quarantine=fq.from_findings([REB]))


class TestArtifact:
    def test_disclaimer_counts_and_seal(self):
        d = doc()
        assert d["disclaimer"] == "BETA — EXPERIMENTAL MODEL ESTIMATES"
        assert "INCONCLUSIVE" in d["not_validated"]
        # no accuracy or calibration CLAIM anywhere; the only mentions are in the denials
        # themselves -- `not_validated` and the interval notice, both checked word for word below.
        body = json.dumps({k: v for k, v in d.items()
                           if k not in ("not_validated", "interval_notice")})
        for claim in ("85%", "accurate", "accuracy", "calibrated", "confidence"):
            assert claim not in body
        assert "No calibrated probability, confidence level or accuracy figure is claimed" in d["not_validated"]
        assert d["interval_notice"] == bf.INTERVAL_NOTICE
        assert "nominal coverage only, not guaranteed accuracy" in d["interval_notice"]
        assert "INCONCLUSIVE" in d["interval_notice"]
        assert d["counts"]["stat_estimates_displayed"] == 3 and d["counts"]["stat_estimates_withheld"] == 0
        assert d["counts"]["pregame_games"] == 1 and d["counts"]["late_issued_games"] == 0
        assert bf.verify(d)

    def test_withheld_statistics_are_counted_and_carry_no_number(self):
        d = bf.build(games=[{**game(), "players": [{**game()["players"][0],
                     "stats": {"pts": bf.stat_cell(None, "data_quality_quarantine:x"),
                               "reb": bf.stat_cell(5.0, None), "ast": bf.stat_cell(5.0, None)}}]}],
                     issued_at=TIP - dt.timedelta(minutes=30), warehouse_sha256="w" * 64,
                     model_provenance={}, gate={}, quarantine=fq.Quarantine())
        p = d["games"][0]["players"][0]
        assert p["stats"]["pts"] == {"value": None, "reason": "data_quality_quarantine:x"}
        assert p["stats"]["reb"]["value"] == 5.0 and p["stats"]["reb"]["reason"] is None
        assert d["counts"]["stat_estimates_displayed"] == 2 and d["counts"]["stat_estimates_withheld"] == 1

    def test_tampering_breaks_the_seal(self):
        d = doc()
        assert not bf.verify({**d, "disclaimer": "VALIDATED FORECAST"})
        tampered = json.loads(json.dumps(d))
        tampered["games"][0]["players"][0]["stats"]["pts"]["value"] = 99.0
        assert not bf.verify(tampered)

    def test_a_late_game_cannot_claim_authentic_pregame(self):
        d = doc(mode="late")
        assert d["counts"]["late_issued_games"] == 1
        assert bf.verify(d)
        lying = json.loads(json.dumps(d))
        lying["games"][0]["timing"]["authentic_pregame"] = True
        assert not bf.verify(lying)

    def test_write_once(self, tmp_path):
        p = bf.write_once(tmp_path / "beta.json", doc())
        assert not os.access(p, os.W_OK)
        with pytest.raises(FileExistsError):
            bf.write_once(p, doc())

    def test_unverifiable_document_is_not_written(self, tmp_path):
        with pytest.raises(ValueError, match="does not verify"):
            bf.write_once(tmp_path / "x.json", {**doc(), "disclaimer": "nope"})
        assert not (tmp_path / "x.json").exists()


def conditional(point, offsets=((-2.0, 2.0), (-4.0, 4.0), (-6.0, 6.0))):
    """One stat's block in `pregame_inference.conditional_intervals` shape."""
    levels = {}
    for lvl, (a, b) in zip(bf.INTERVAL_LEVELS, offsets):
        lo = max(point + a, 0.0)
        levels[lvl] = {"nominal_coverage": float(lvl), "lower": lo,
                       "upper": max(max(point + b, 0.0), lo), "offsets": [a, b],
                       "lower_clipped_at_zero": point + a < 0}
    return {"status": "predicted", "point": point, "point_name": "pts_conditional",
            "method": "frozen_val_early_abs_conformal", "calibration_version": "step8d2-8d54345b",
            "artifact_sha256": "d" * 64, "levels": levels}


class TestIntervalCells:
    """8D.2 intervals on the display artifact: versioned, nested, never fabricated.

    The bounds themselves are `pregame_inference`'s, already verified against the frozen
    prospective protocol and the 8D.2 artifact hashes. What is tested here is the display
    contract: the cell shape, that rounding did not break the invariants, that a cell with no
    number never carries bounds, and that a v1 artifact is still read and verified.
    """

    def test_a_predicted_cell_carries_three_nested_levels_and_nothing_else(self):
        cell = bf.interval_cell(conditional(20.0))
        assert cell["status"] == "predicted" and set(cell["levels"]) == {"0.5", "0.8", "0.9"}
        assert cell["levels"]["0.5"] == {"nominal_coverage": 0.5, "lower": 18.0, "upper": 22.0}
        assert cell["levels"]["0.9"] == {"nominal_coverage": 0.9, "lower": 14.0, "upper": 26.0}
        # the method and the artifact hashes belong to the run, not to 1,000 cells
        assert "method" not in cell and "artifact_sha256" not in cell and "offsets" not in cell
        assert bf.intervals_well_formed(cell)

    def test_bounds_are_rounded_like_the_point_and_still_nested(self):
        cell = bf.interval_cell(conditional(20.0 / 3, ((-0.001, 0.001), (-1.5, 1.5), (-3.0, 3.0))))
        assert cell["levels"]["0.5"] == {"nominal_coverage": 0.5, "lower": 6.67, "upper": 6.67}
        assert bf.intervals_well_formed(cell)

    def test_a_lower_bound_clipped_at_zero_is_kept_not_negative(self):
        cell = bf.interval_cell(conditional(1.0))
        assert cell["levels"]["0.9"]["lower"] == 0.0
        assert bf.intervals_well_formed(cell)

    @pytest.mark.parametrize("given,reason", [
        (None, "interval_unavailable"),
        ({"status": "abstained", "abstention_reason": "no_conditional_prediction"},
         "no_conditional_prediction"),
        ({"status": "abstained", "abstention_reason": "interval_calibration_unavailable"},
         "interval_calibration_unavailable"),
    ])
    def test_an_unavailable_interval_abstains_with_its_reason_and_no_bounds(self, given, reason):
        cell = bf.interval_cell(given)
        assert cell == {"status": "abstained", "reason": reason}
        assert bf.intervals_well_formed(cell)

    def test_a_missing_level_abstains_rather_than_shipping_two(self):
        short = conditional(20.0)
        del short["levels"]["0.9"]
        assert bf.interval_cell(short) == {"status": "abstained", "reason": "interval_level_missing:0.9"}

    @pytest.mark.parametrize("break_it", [
        lambda c: c["levels"]["0.5"].update(lower=30.0),            # lower above upper
        lambda c: c["levels"]["0.9"].update(lower=19.0),            # 50% not inside 90%
        lambda c: c["levels"]["0.8"].update(upper=21.0),            # 80% not inside 90%
        lambda c: c["levels"]["0.5"].update(lower=-1.0),            # negative bound
        lambda c: c["levels"]["0.5"].update(nominal_coverage=0.6),  # mislabelled level
        lambda c: c["levels"].pop("0.8"),                           # a level gone
    ])
    def test_broken_bounds_are_refused(self, break_it):
        cell = bf.interval_cell(conditional(20.0))
        break_it(cell)
        assert not bf.intervals_well_formed(cell)

    def test_rounding_that_broke_nesting_would_raise_rather_than_publish(self, monkeypatch):
        monkeypatch.setattr(bf, "INTERVAL_LEVELS", ("0.9", "0.8", "0.5"))  # widest first: not nested
        with pytest.raises(ValueError, match="not nested"):
            bf.interval_cell(conditional(20.0, ((-6.0, 6.0), (-4.0, 4.0), (-2.0, 2.0))))


class TestIntervalArtifact:
    def stat_cells(self, pts_interval, pts_value=20.0):
        g = game()
        p = g["players"][0]
        p["minutes"] = bf.stat_cell(30.0, None, bf.interval_cell(conditional(30.0)))
        p["stats"] = {s: bf.stat_cell(pts_value if s == "pts" else 5.0, None,
                                      pts_interval if s == "pts" else bf.interval_cell(conditional(5.0)))
                      for s in bf.STATS}
        return bf.build(games=[g], issued_at=TIP - dt.timedelta(minutes=30),
                        warehouse_sha256="w" * 64, model_provenance={}, gate={},
                        quarantine=fq.Quarantine())

    def test_the_schema_is_versioned_and_v1_is_still_supported(self):
        assert bf.SCHEMA == "beta-forecast-2"
        assert bf.SUPPORTED_SCHEMAS == ("beta-forecast-1", "beta-forecast-2")

    def test_intervals_are_counted_and_the_artifact_verifies(self):
        d = self.stat_cells(bf.interval_cell(conditional(20.0)))
        assert d["counts"]["interval_estimates_displayed"] == 4      # minutes + 3 stats
        assert d["counts"]["interval_estimates_withheld"] == 0
        assert bf.verify(d)

    def test_an_abstained_interval_is_counted_as_withheld(self):
        d = self.stat_cells(bf.interval_cell(None))
        assert d["counts"]["interval_estimates_displayed"] == 3
        assert d["counts"]["interval_estimates_withheld"] == 1
        assert bf.verify(d)

    def test_bounds_around_a_number_the_artifact_does_not_hold_are_refused(self):
        """The one way intervals could imply an estimate that was withheld."""
        d = self.stat_cells(bf.interval_cell(conditional(20.0)))
        cell = d["games"][0]["players"][0]["stats"]["pts"]
        cell["value"], cell["reason"] = None, "conditional_ineligible:insufficient_history"
        d["forecast_sha256"] = bf.forecast_sha256(d)
        assert not bf.intervals_consistent(d) and not bf.verify(d)

    def test_a_shown_number_may_abstain_from_bounds(self):
        d = self.stat_cells(bf.interval_cell({"status": "abstained",
                                              "abstention_reason": "no_conditional_prediction"}))
        assert bf.verify(d)

    def test_broken_bounds_in_a_built_artifact_fail_verification(self):
        d = self.stat_cells(bf.interval_cell(conditional(20.0)))
        d["games"][0]["players"][0]["stats"]["pts"]["intervals"]["levels"]["0.5"]["lower"] = 99.0
        d["forecast_sha256"] = bf.forecast_sha256(d)
        assert not bf.verify(d)

    def test_a_v1_artifact_still_verifies_and_claims_no_intervals(self):
        """Published v1 snapshots are never rewritten, and the page view carries games forward."""
        d = doc()
        v1 = {**d, "schema_version": "beta-forecast-1"}
        for p in v1["games"][0]["players"]:
            p["minutes"].pop("intervals", None)
            for s in bf.STATS:
                p["stats"][s].pop("intervals", None)
        v1["forecast_sha256"] = bf.forecast_sha256(v1)
        assert bf.verify(v1)
        assert bf.interval_counts(v1["games"]) == {"interval_estimates_displayed": 0,
                                                   "interval_estimates_withheld": 0}

    def test_an_unknown_schema_is_still_refused(self):
        d = doc()
        d["schema_version"] = "beta-forecast-3"
        d["forecast_sha256"] = bf.forecast_sha256(d)
        assert not bf.verify(d)
