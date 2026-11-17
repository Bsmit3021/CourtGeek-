"""Forecasting data-quality quarantine. RESEARCH_ONLY, pure, offline.

Protocol-1 already prescribes the policy this module implements:

    "quarantine_exception": "affected team and its opponents' PTS/REB/AST abstain
                             until a reviewed manifest entry exists"

The warehouse integrity validator is **not** touched: it still reports every unresolved discrepancy,
and `warehouse_topup.validate` still fails. This is a separate, narrower gate that answers a
different question — not "is the warehouse clean?" but "which observations depend on something
unclean?" — and it answers it by *excluding*, never by admitting.

Three properties hold by construction:
  * **Derived, never hand-written.** The quarantine is built from the validator's own live
    `TeamGameFinding` list, so it cannot drift from what the validator reports and cannot be
    widened by editing a constant.
  * **Nothing is repaired.** A contaminated team total is replaced with `None`, which the existing
    opponent-feature code already treats as poisoning its whole window. No value is substituted,
    corrected, or reclassified as verified.
  * **Participation and minutes are unaffected**, because neither model reads opponent features.
    Only PTS/REB/AST abstain, exactly as protocol-1 says.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from backend.services.data import opponent_features as of

#: The classifications the validator counts as failing. An entry that a reviewed manifest already
#: explains (known_unresolved, provider_inconsistency, resolved) is NOT quarantined here: the
#: manifest is the review record, and the validator keeps policing it.
FAILING = ("unexplained", "mismatched", "regressed")
#: Only the statistics opponent context is built from. A discrepancy in anything else cannot reach
#: a player feature through `opponent_features`.
STATS = tuple(of.STATS)                                   # ("pts", "reb", "ast")
REASON = "data_quality_quarantine"


@dataclass(frozen=True)
class Quarantine:
    """Team-games whose reported totals are unresolved, keyed by ESPN team id."""
    #: (game_id, team_espn_id, stat) — the stat of THAT team's total that does not reconcile.
    triples: Tuple[Tuple[str, str, str], ...] = ()
    #: Failing findings that touch no opponent-context stat; recorded so nothing is silently dropped.
    out_of_scope: Tuple[Tuple[str, str, str], ...] = ()

    @property
    def game_ids(self) -> Set[str]:
        return {g for g, _, _ in self.triples}

    @property
    def team_espn_ids(self) -> Set[str]:
        return {t for _, t, _ in self.triples}

    def stats_for(self, game_id: str, team_espn_id: str) -> Set[str]:
        return {s for g, t, s in self.triples if g == game_id and t == team_espn_id}

    def covers(self, findings: Sequence[Any]) -> bool:
        """True when every failing finding is represented here (in scope or explicitly out of it)."""
        return not set(_failing_triples(findings)) - set(self.triples) - set(self.out_of_scope)

    def record(self) -> Dict[str, Any]:
        """What a prediction record carries, so a reader can see exactly what was excluded."""
        return {"policy": REASON, "protocol_rule": "affected team and its opponents' PTS/REB/AST "
                                                   "abstain until a reviewed manifest entry exists",
                "quarantined_team_games": [{"game_id": g, "team_espn_id": t, "stat": s}
                                           for g, t, s in sorted(self.triples)],
                "out_of_scope_findings": [{"game_id": g, "team_espn_id": t, "stat": s}
                                          for g, t, s in sorted(self.out_of_scope)],
                "stats_abstained": list(STATS), "participation_and_minutes_affected": False}


def _failing_triples(findings: Sequence[Any]) -> List[Tuple[str, str, str]]:
    out = []
    for f in findings:
        if getattr(f, "classification", None) not in FAILING:
            continue
        for stat in sorted(getattr(f, "differences", {}) or {}):
            out.append((str(f.game_id), str(f.team_espn_id), str(stat)))
    return out


def from_findings(findings: Sequence[Any]) -> Quarantine:
    """Build the quarantine from the validator's own findings. Nothing else is a valid source."""
    inside, outside = [], []
    for triple in _failing_triples(findings):
        (inside if triple[2] in STATS else outside).append(triple)
    return Quarantine(tuple(sorted(set(inside))), tuple(sorted(set(outside))))


# --------------------------------------------------------------------------- opponent context


def apply_to_opponent_games(games: Dict[int, List[of.TeamGame]], fixtures: Dict[str, of.Fixture],
                            quarantine: Quarantine, espn_to_wh: Dict[str, int]) -> Dict[int, List[of.TeamGame]]:
    """A copy of the opponent-context index with every contaminated `allowed` value set to None.

    `opponent_features.load` puts one team's reported totals into the OTHER team's `allowed` dict
    (what that other team let through), so a discrepancy in team T's total corrupts T's opponent's
    allowed value for that game. The nulling therefore lands on the opposing team's entry.

    `features()` already returns None for a stat when any value in its window is None, so a single
    quarantined game inside a 10-game window suppresses that stat for everyone facing that opponent
    — without inventing a value for it.
    """
    if not quarantine.triples:
        return games
    by_game: Dict[Tuple[str, int], Set[str]] = {}
    for gid, espn_team, stat in quarantine.triples:
        wh_team = espn_to_wh.get(str(espn_team))
        fixture = fixtures.get(gid)
        if wh_team is None or fixture is None:
            continue                                      # not a franchise fixture we index
        other = fixture.away_team_id if wh_team == fixture.home_team_id else (
            fixture.home_team_id if wh_team == fixture.away_team_id else None)
        if other is not None:
            by_game.setdefault((gid, other), set()).add(stat)
    if not by_game:
        return games
    out: Dict[int, List[of.TeamGame]] = {}
    for team, rows in games.items():
        new_rows = []
        for g in rows:
            drop = by_game.get((g.game_id, team))
            if drop:
                allowed = {k: (None if k in drop else v) for k, v in g.allowed.items()}
                new_rows.append(of.TeamGame(g.game_id, g.team_id, g.start, allowed))
            else:
                new_rows.append(g)
        out[team] = new_rows
    return out


# --------------------------------------------------------------------------- per-player gate


def quarantined_wh_teams(quarantine: Quarantine, espn_to_wh: Dict[str, int]) -> Set[int]:
    """Warehouse team ids whose own reported totals are unresolved (protocol-1's 'affected team')."""
    return {w for t in quarantine.team_espn_ids for w in [espn_to_wh.get(str(t))] if w is not None}


def team_window_contaminated(team: Optional[int], cutoff, games: Dict[int, List[of.TeamGame]],
                             quarantine: Quarantine) -> Optional[str]:
    """The quarantined game inside this opponent's usable window, if any.

    Mirrors `opponent_features.features`: the same 10-game window, the same point-in-time cutoff.
    Returned so the abstention names the game that caused it rather than being unexplained.
    """
    if team is None or not quarantine.triples:
        return None
    prior = [g for g in games.get(team, ()) if g.start <= cutoff]
    for g in prior[-of.WINDOW:]:
        if g.game_id in quarantine.game_ids:
            return g.game_id
    return None


def stats_block_reason(*, team: Optional[int], opponent: Optional[int], cutoff,
                       games: Dict[int, List[of.TeamGame]], quarantine: Quarantine,
                       espn_to_wh: Dict[str, int]) -> Optional[str]:
    """Why PTS/REB/AST must abstain for a player of `team` facing `opponent`, or None to proceed.

    Protocol-1 blocks the affected team *and* its opponents. Participation and minutes never reach
    here: neither model reads opponent context.
    """
    if not quarantine.triples:
        return None
    affected = quarantined_wh_teams(quarantine, espn_to_wh)
    if team is not None and team in affected:
        return f"{REASON}:own_team_totals_unresolved"
    if opponent is not None and opponent in affected:
        return f"{REASON}:opponent_totals_unresolved"
    gid = team_window_contaminated(opponent, cutoff, games, quarantine)
    if gid is not None:
        return f"{REASON}:opponent_window_includes_{gid}"
    return None
