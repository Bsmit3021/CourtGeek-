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
        # no accuracy or calibration CLAIM anywhere; the only mentions are in the denial itself
        body = json.dumps({k: v for k, v in d.items() if k != "not_validated"})
        for claim in ("85%", "accurate", "accuracy", "calibrated", "confidence"):
            assert claim not in body
        assert "No calibrated probability, confidence level or accuracy figure is claimed" in d["not_validated"]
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
