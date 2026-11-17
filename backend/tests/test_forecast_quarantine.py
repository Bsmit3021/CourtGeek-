"""Forecasting data-quality quarantine: deterministic, offline, synthetic findings only."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Dict, Optional

import pytest

from backend.services.data import opponent_features as of
from backend.services.research import forecast_quarantine as fq

T0 = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
ESPN_TO_WH = {"1": 11, "2": 22, "3": 33}


@dataclass
class Finding:
    """Shape of validate_warehouse_integrity.TeamGameFinding."""
    game_id: str
    team_espn_id: str
    classification: str
    differences: Dict[str, Dict[str, float]]
    reason: Optional[str] = None


def diff(stat: str, players: float, team: float) -> Dict[str, Dict[str, float]]:
    return {stat: {"players": players, "team": team}}


def index(n: int = 12, dirty: Optional[Dict[str, Any]] = None):
    """A 2-team schedule: team 11 hosts team 22 n times. `allowed` is the other side's total."""
    games: Dict[int, list] = {11: [], 22: []}
    fixtures: Dict[str, of.Fixture] = {}
    for k in range(n):
        gid = f"g{k:03d}"
        fixtures[gid] = of.Fixture(11, 22)
        start = T0 + dt.timedelta(days=k)
        games[11].append(of.TeamGame(gid, 11, start, {"pts": 100.0, "reb": 40.0, "ast": 25.0}))
        games[22].append(of.TeamGame(gid, 22, start, {"pts": 110.0, "reb": 45.0, "ast": 28.0}))
    return games, fixtures


class TestDerivation:
    def test_built_only_from_failing_findings(self):
        q = fq.from_findings([
            Finding("g1", "1", "unexplained", diff("reb", 40, 41)),
            Finding("g2", "2", "mismatched", diff("ast", 25, 26)),
            Finding("g3", "3", "regressed", diff("pts", 100, 101)),
            Finding("g4", "1", "known_unresolved", diff("reb", 40, 41)),      # reviewed: not quarantined
            Finding("g5", "2", "provider_inconsistency", diff("reb", 40, 41)),
            Finding("g6", "3", "resolved", diff("reb", 40, 41)),
            Finding("g7", "1", "stale", diff("reb", 40, 41)),
        ])
        assert q.triples == (("g1", "1", "reb"), ("g2", "2", "ast"), ("g3", "3", "pts"))
        assert q.team_espn_ids == {"1", "2", "3"} and q.game_ids == {"g1", "g2", "g3"}

    def test_out_of_scope_findings_are_recorded_not_dropped(self):
        q = fq.from_findings([Finding("g1", "1", "unexplained", diff("minutes", 240, 241))])
        assert q.triples == () and q.out_of_scope == (("g1", "1", "minutes"),)
        assert q.covers([Finding("g1", "1", "unexplained", diff("minutes", 240, 241))])

    def test_covers_detects_an_unrepresented_finding(self):
        findings = [Finding("g1", "1", "unexplained", diff("reb", 40, 41))]
        assert fq.from_findings(findings).covers(findings)
        assert not fq.Quarantine().covers(findings)
        extra = findings + [Finding("g9", "2", "unexplained", diff("ast", 25, 26))]
        assert not fq.from_findings(findings).covers(extra)

    def test_multi_stat_finding_expands(self):
        q = fq.from_findings([Finding("g1", "1", "unexplained", {**diff("reb", 1, 2), **diff("ast", 3, 4)})])
        assert q.triples == (("g1", "1", "ast"), ("g1", "1", "reb"))

    def test_record_states_the_policy_without_claiming_a_value(self):
        r = fq.from_findings([Finding("g1", "1", "unexplained", diff("reb", 40, 41))]).record()
        assert r["policy"] == "data_quality_quarantine"
        assert r["quarantined_team_games"] == [{"game_id": "g1", "team_espn_id": "1", "stat": "reb"}]
        assert r["stats_abstained"] == ["pts", "reb", "ast"]
        assert r["participation_and_minutes_affected"] is False
        assert "41" not in str(r) and "40" not in str(r)        # no reported total is restated as fact


class TestOpponentContext:
    def test_nulls_the_opposing_teams_allowed_value_only(self):
        games, fixtures = index()
        q = fq.from_findings([Finding("g005", "1", "unexplained", diff("reb", 40, 41))])
        out = fq.apply_to_opponent_games(games, fixtures, q, ESPN_TO_WH)
        # team 11's reported reb lands in team 22's "allowed", so 22's entry is the one nulled
        g22 = next(g for g in out[22] if g.game_id == "g005")
        assert g22.allowed["reb"] is None and g22.allowed["pts"] == 110.0 and g22.allowed["ast"] == 28.0
        g11 = next(g for g in out[11] if g.game_id == "g005")
        assert g11.allowed == {"pts": 100.0, "reb": 40.0, "ast": 25.0}       # untouched
        assert all(g.allowed["reb"] is not None for g in out[22] if g.game_id != "g005")
        assert games[22][5].allowed["reb"] == 45.0                           # input not mutated

    def test_a_quarantined_game_suppresses_the_whole_window_without_imputing(self):
        games, fixtures = index(n=12)
        q = fq.from_findings([Finding("g005", "1", "unexplained", diff("reb", 40, 41))])
        out = fq.apply_to_opponent_games(games, fixtures, q, ESPN_TO_WH)

        class S:
            game_id = "g999"
            cutoff = T0 + dt.timedelta(days=12) + of.pf.POSTGAME_LAG
        fixtures["g999"] = of.Fixture(11, 22)
        feats = of.features(S(), 11, 22, out, fixtures)
        assert feats["opp_allowed_reb_l10"] is None                           # poisoned, not averaged
        assert feats["opp_allowed_pts_l10"] == 110.0 and feats["opp_allowed_ast_l10"] == 28.0
        clean = of.features(S(), 11, 22, games, fixtures)
        assert clean["opp_allowed_reb_l10"] == 45.0                           # unquarantined baseline

    def test_no_quarantine_returns_the_same_object(self):
        games, fixtures = index()
        assert fq.apply_to_opponent_games(games, fixtures, fq.Quarantine(), ESPN_TO_WH) is games

    def test_unmapped_team_or_unknown_fixture_is_ignored_safely(self):
        games, fixtures = index()
        q = fq.from_findings([Finding("g005", "99", "unexplained", diff("reb", 1, 2)),
                              Finding("nosuch", "1", "unexplained", diff("reb", 1, 2))])
        out = fq.apply_to_opponent_games(games, fixtures, q, ESPN_TO_WH)
        assert all(g.allowed["reb"] is not None for g in out[22])


class TestPlayerGate:
    def _args(self, **over):
        games, fixtures = index()
        base = {"team": 22, "opponent": 11, "cutoff": T0 + dt.timedelta(days=12),
                "games": games, "quarantine": fq.Quarantine(), "espn_to_wh": ESPN_TO_WH}
        base.update(over)
        return base

    def test_no_quarantine_blocks_nobody(self):
        assert fq.stats_block_reason(**self._args()) is None

    def test_own_team_and_opponent_both_abstain(self):
        q = fq.from_findings([Finding("g005", "1", "unexplained", diff("reb", 40, 41))])   # espn 1 -> wh 11
        assert fq.stats_block_reason(**self._args(quarantine=q, team=11, opponent=22)) == \
            "data_quality_quarantine:own_team_totals_unresolved"
        assert fq.stats_block_reason(**self._args(quarantine=q, team=22, opponent=11)) == \
            "data_quality_quarantine:opponent_totals_unresolved"

    def test_an_unrelated_opponent_whose_window_holds_a_quarantined_game_abstains(self):
        games, fixtures = index()
        q = fq.Quarantine((("g005", "9", "reb"),))            # team 9 is not in the map
        r = fq.stats_block_reason(**self._args(quarantine=q, team=33, opponent=22))
        assert r == "data_quality_quarantine:opponent_window_includes_g005"

    def test_a_quarantined_game_outside_the_window_does_not_block(self):
        games, _ = index(n=20)                                 # g005 is 15 games back
        q = fq.Quarantine((("g005", "9", "reb"),))
        args = self._args(quarantine=q, team=33, opponent=22, games=games,
                          cutoff=T0 + dt.timedelta(days=20))
        assert fq.stats_block_reason(**args) is None
        assert fq.team_window_contaminated(22, T0 + dt.timedelta(days=20), games, q) is None

    def test_point_in_time_cutoff_is_respected(self):
        games, _ = index(n=12)
        q = fq.Quarantine((("g010", "9", "reb"),))
        # before g010 happened it is not in any usable window
        assert fq.stats_block_reason(**self._args(quarantine=q, team=33, opponent=22,
                                                  cutoff=T0 + dt.timedelta(days=5))) is None
        assert fq.stats_block_reason(**self._args(quarantine=q, team=33, opponent=22,
                                                  cutoff=T0 + dt.timedelta(days=12))) is not None

    def test_missing_team_ids_never_crash(self):
        q = fq.from_findings([Finding("g005", "1", "unexplained", diff("reb", 1, 2))])
        assert fq.stats_block_reason(**self._args(quarantine=q, team=None, opponent=None)) is None
        assert fq.team_window_contaminated(None, T0, {}, q) is None


class TestValidatorUnchanged:
    def test_reviewed_manifest_entries_are_not_quarantined(self):
        """The manifest is the review record; quarantine is only for unreviewed failures."""
        q = fq.from_findings([Finding("g1", "1", "known_unresolved", diff("reb", 40, 41)),
                              Finding("g2", "2", "provider_inconsistency", diff("ast", 25, 26))])
        assert q.triples == () and q.team_espn_ids == set()

    def test_findings_do_not_change_the_gate_verdict(self):
        """`validate` must decide `ok` before the findings are attached."""
        import inspect
        from backend.services.research import warehouse_topup as wt
        src = inspect.getsource(wt.validate)
        assert src.index('out["ok"] =') < src.index('out["team_game_findings"]')
