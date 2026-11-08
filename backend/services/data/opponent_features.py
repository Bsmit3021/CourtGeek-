"""Leakage-safe opponent context for player models: what the opponent has allowed recently.

For a sample (athlete, game) the opponent is the game's other team. Its
features are the points, rebounds and assists its opponents put up against it
in its last `n` finished franchise games (season types 2, 3 and 5), read from
the games table's team box totals.

Verification and leakage rules
------------------------------
- The sample's `opponent_team_id` must equal the other side of the game's
  `games` row (both pregame-known); otherwise the features are missing.
- A prior game is used only once `start + POSTGAME_LAG <= cutoff`, the rule
  `player_features` uses, so the target game and anything still in progress
  are never read.
- Only games between two franchises count, and every one of the last `n`
  must carry the totals; a short or incomplete window leaves the feature
  missing (None) rather than shortened or imputed.

These are kept apart from `player_features.Sample.features` on purpose, so
the Step 8B and 8C.1 feature schemas and artifacts are unchanged.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

from backend.services.data import player_features as pf

WINDOW = 10
STATS = ("pts", "reb", "ast")
FEATURES = tuple(f"opp_allowed_{s}_l{WINDOW}" for s in STATS)
_ALLOWED = re.compile(r"^opp_allowed_(?:pts|reb|ast)_l10$")
POSTGAME_SEASON_TYPES = (2, 3, 5)


def assert_names_safe(names: Iterable[str]) -> None:
    for name in names:
        if name in pf.BANNED_FEATURES or not _ALLOWED.match(name):
            raise pf.LeakageError(f"opponent feature {name!r} is banned or not on the allowlist")


assert_names_safe(FEATURES)


@dataclass(frozen=True)
class TeamGame:
    game_id: str
    team_id: int
    start: dt.datetime
    allowed: Dict[str, Optional[float]]


@dataclass(frozen=True)
class Fixture:
    home_team_id: int
    away_team_id: int


def load(conn) -> tuple:
    """(team -> [TeamGame] by start, game_id -> Fixture). Read-only."""
    rows = conn.execute(
        "SELECT g.game_id, g.date_utc, g.season_type, g.home_team_id, g.away_team_id, g.home_score, g.away_score, "
        "g.home_reb, g.away_reb, g.home_ast, g.away_ast, "
        "(h.conference IS NOT NULL AND a.conference IS NOT NULL) AS franchise "
        "FROM games g JOIN teams h ON h.team_id = g.home_team_id JOIN teams a ON a.team_id = g.away_team_id").fetchall()
    games: Dict[int, List[TeamGame]] = defaultdict(list)
    fixtures: Dict[str, Fixture] = {}
    for r in rows:
        gid, home, away = str(r[0]), int(r[3]), int(r[4])
        fixtures[gid] = Fixture(home, away)
        if not r[11] or int(r[2]) not in POSTGAME_SEASON_TYPES:
            continue
        start = pf.parse_time(r[1])
        num = lambda v: None if v is None else float(v)
        games[home].append(TeamGame(gid, home, start, {"pts": num(r[6]), "reb": num(r[8]), "ast": num(r[10])}))
        games[away].append(TeamGame(gid, away, start, {"pts": num(r[5]), "reb": num(r[7]), "ast": num(r[9])}))
    for team in games:
        games[team].sort(key=lambda g: (g.start, g.game_id))
    return dict(games), fixtures


def features(sample: pf.Sample, team_id: int, opponent_team_id: Optional[int],
             games: Dict[int, List[TeamGame]], fixtures: Dict[str, Fixture]) -> Dict[str, Optional[float]]:
    empty = {name: None for name in FEATURES}
    fixture = fixtures.get(sample.game_id)
    if fixture is None or opponent_team_id is None:
        return empty
    expected = fixture.away_team_id if team_id == fixture.home_team_id else (
        fixture.home_team_id if team_id == fixture.away_team_id else None)
    if expected is None or expected != opponent_team_id:
        return empty
    usable_until = sample.cutoff - pf.POSTGAME_LAG
    prior = [g for g in games.get(opponent_team_id, ()) if g.start <= usable_until and g.game_id != sample.game_id]
    window = prior[-WINDOW:]
    if len(window) < WINDOW:
        return empty
    out = {}
    for stat in STATS:
        values = [g.allowed[stat] for g in window]
        out[f"opp_allowed_{stat}_l{WINDOW}"] = None if any(v is None for v in values) else sum(values) / WINDOW
    return out


def context(items: Sequence, games, fixtures) -> Dict[str, Dict[str, Optional[float]]]:
    """key -> opponent features, for Step 8B `Item`s."""
    out = {}
    for i in items:
        o = i.verdict.observation
        out[i.key] = features(i.sample, o.team_id, o.opponent_team_id, games, fixtures)
    return out
