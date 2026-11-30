"""CourtGeek's player-history read contract.

The first read over `courtgeek_player_games`. Pure: no network, no clock, no
writes — a query and a shape, so the same function serves the publisher, a
test and a future API without any of them re-deriving the rules.

**What a "history" is here.** The last N *completed, played* observations for
one canonical athlete, oldest first. Four rules make that precise, and each
one is a decision the caller must not be left to make:

1. **Completed only.** A row is admitted only if its `game_id` is in `games`,
   which is results-only. A line observed while the game is still in
   `scheduled_games` is a live, unfinished fact and has no place in a window.
   The ingest already refuses incomplete games; this join means the contract
   does not *depend* on that holding.
2. **A DNP is not a game played.** `did_not_play = 1` rows are excluded from
   the window entirely rather than entering it as zeros — but they are
   **counted** and reported as `dnp_games`, because "he sat out four of the
   last nine" is the fact a research surface is actually asking about. An
   excluded row that is also invisible is a silent sample change.
3. **NULL is not zero.** Every statistic is `Optional[float]`. The provider
   publishing no minutes for a player who scored twelve points is a real,
   observed state, and it renders as missing. Nothing here substitutes a
   default, a mean, or a zero.
4. **Ordering is `(date_utc, game_id)` ascending**, the same key
   `Warehouse.iter_games` uses. The window is taken off the *newest* end and
   then returned oldest-first, so a caller may index positionally.
5. **One season at a time, when asked.** `season` (ESPN's end-year number,
   as stored) scopes the window, both counts and the athlete list together.
   Without it, games from earlier seasons enter a window the moment they are
   backfilled, and `completed_observations` stops meaning "this season". The
   publisher always passes one; `None` reads every season, for a caller that
   genuinely wants the whole corpus.

**Observed, never predicted.** Every field is a statistic a provider
published, carrying that provider's `source`, `source_hash` and `observed_at`.
There is no probability, no projection and no derived rate in this module, and
a mean over these rows would be a new claim needing its own contract.

Identity is the provider's — `(provider, athlete_id)`, mirroring
`AthleteIdentity` in `src/lib/athleteIdentity.ts`. An athlete with no row in
`courtgeek_athletes` returns `None`: *we have never seen this player* and
*this player has no completed games* are different answers, and a caller that
cannot tell them apart will render the wrong one.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from backend.services.data.warehouse import Warehouse

#: Windows the consumer surfaces ask for. Not a validation list — any
#: positive `limit` is legal — but these are the ones that are tested. The
#: model features keep their own `player_features.WINDOWS` (3, 5, 10), which
#: this tuple neither reads nor changes.
WINDOWS: Tuple[int, ...] = (3, 5, 10, 20)

#: The widest window served, and therefore how many observations per athlete
#: a published artifact needs to carry. Bounding the artifact at the contract
#: it serves is what keeps it from growing with the season.
MAX_WINDOW: int = max(WINDOWS)


@dataclass(frozen=True)
class AthleteIdentity:
    """The provider's identity for a player, as recorded."""

    provider: str
    athlete_id: str
    display_name: str
    short_name: Optional[str] = None
    #: ESPN publishes `guid` beside `id`; which survives a trade is unknown,
    #: so both are carried rather than one being chosen here.
    guid: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "athlete_id": self.athlete_id,
            "display_name": self.display_name,
            "short_name": self.short_name,
            "guid": self.guid,
        }


@dataclass(frozen=True)
class PlayerObservation:
    """One completed, played line. Statistics are the provider's or absent."""

    game_id: str
    date_utc: str
    season: int
    season_type: int
    team_id: int
    team: Optional[str]
    team_abbreviation: Optional[str]
    opponent_team_id: Optional[int]
    opponent: Optional[str]
    opponent_abbreviation: Optional[str]
    home: Optional[bool]
    starter: Optional[bool]
    ejected: Optional[bool]
    minutes: Optional[float]
    pts: Optional[float]
    reb: Optional[float]
    ast: Optional[float]
    #: Provenance travels with the observation, never alongside it.
    source: str
    source_hash: str
    observed_at: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "game_id": self.game_id,
            "date_utc": self.date_utc,
            "season": self.season,
            "season_type": self.season_type,
            "team_id": self.team_id,
            "team": self.team,
            "team_abbreviation": self.team_abbreviation,
            "opponent_team_id": self.opponent_team_id,
            "opponent": self.opponent,
            "opponent_abbreviation": self.opponent_abbreviation,
            "home": self.home,
            "starter": self.starter,
            "ejected": self.ejected,
            "minutes": self.minutes,
            "pts": self.pts,
            "reb": self.reb,
            "ast": self.ast,
            "source": self.source,
            "source_hash": self.source_hash,
            "observed_at": self.observed_at,
        }


@dataclass(frozen=True)
class PlayerHistory:
    """A bounded window of observations, plus what was left out of it."""

    identity: AthleteIdentity
    #: How many observations were asked for.
    window: int
    #: Oldest first.
    observations: List[PlayerObservation] = field(default_factory=list)
    #: Completed games this player actually played, in the season read (or
    #: over the whole corpus when the read was not scoped to one).
    completed_observations: int = 0
    #: Completed games recorded as a DNP, and therefore not in `observations`.
    dnp_games: int = 0

    @property
    def truncated(self) -> bool:
        """True when the player has more played games than the window shows."""
        return self.completed_observations > len(self.observations)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "identity": self.identity.as_dict(),
            "window": self.window,
            "basis": "observed",
            "completed_observations": self.completed_observations,
            "dnp_games": self.dnp_games,
            "truncated": self.truncated,
            "observations": [o.as_dict() for o in self.observations],
        }


def _bool(value: Any) -> Optional[bool]:
    """SQLite stores these as 0/1/NULL. NULL stays NULL, never False."""
    return None if value is None else bool(value)


def _float(value: Any) -> Optional[float]:
    return None if value is None else float(value)


_SELECT = """
SELECT p.game_id, p.date_utc, p.season, p.season_type, p.team_id,
       p.opponent_team_id, p.starter, p.ejected,
       p.minutes, p.pts, p.reb, p.ast,
       p.source, p.source_hash, p.observed_at,
       g.home_team_id,
       t.display_name  AS team_name,  t.abbreviation AS team_abbr,
       o.display_name  AS opp_name,   o.abbreviation AS opp_abbr
  FROM courtgeek_player_games p
  -- `games` is results-only, so this join IS the completed-game filter.
  JOIN games g ON g.game_id = p.game_id
  LEFT JOIN teams t ON t.team_id = p.team_id
  LEFT JOIN teams o ON o.team_id = p.opponent_team_id
 WHERE p.provider = ? AND p.athlete_id = ? AND p.did_not_play = 0
   AND (? IS NULL OR p.season = ?)
 ORDER BY p.date_utc DESC, p.game_id DESC
 LIMIT ?
"""

_COUNTS = """
SELECT SUM(CASE WHEN p.did_not_play = 0 THEN 1 ELSE 0 END) AS played,
       SUM(CASE WHEN p.did_not_play = 1 THEN 1 ELSE 0 END) AS dnp
  FROM courtgeek_player_games p
  JOIN games g ON g.game_id = p.game_id
 WHERE p.provider = ? AND p.athlete_id = ?
   AND (? IS NULL OR p.season = ?)
"""


def _observation(row: sqlite3.Row) -> PlayerObservation:
    return PlayerObservation(
        game_id=row["game_id"],
        date_utc=row["date_utc"],
        season=int(row["season"]),
        season_type=int(row["season_type"]),
        team_id=int(row["team_id"]),
        team=row["team_name"],
        team_abbreviation=row["team_abbr"],
        opponent_team_id=(
            None if row["opponent_team_id"] is None else int(row["opponent_team_id"])
        ),
        opponent=row["opp_name"],
        opponent_abbreviation=row["opp_abbr"],
        home=(
            None
            if row["home_team_id"] is None
            else int(row["home_team_id"]) == int(row["team_id"])
        ),
        starter=_bool(row["starter"]),
        ejected=_bool(row["ejected"]),
        minutes=_float(row["minutes"]),
        pts=_float(row["pts"]),
        reb=_float(row["reb"]),
        ast=_float(row["ast"]),
        source=row["source"],
        source_hash=row["source_hash"],
        observed_at=row["observed_at"],
    )


def read_identity(
    warehouse: Warehouse, provider: str, athlete_id: str
) -> Optional[AthleteIdentity]:
    """The recorded identity, or `None` if this athlete was never observed."""
    row = warehouse.conn.execute(
        "SELECT provider, athlete_id, guid, display_name, short_name "
        "FROM courtgeek_athletes WHERE provider = ? AND athlete_id = ?",
        (provider, str(athlete_id)),
    ).fetchone()
    if row is None:
        return None
    return AthleteIdentity(
        provider=row["provider"],
        athlete_id=row["athlete_id"],
        display_name=row["display_name"],
        short_name=row["short_name"],
        guid=row["guid"],
    )


def read_player_history(
    warehouse: Warehouse,
    provider: str,
    athlete_id: str,
    limit: int = MAX_WINDOW,
    season: Optional[int] = None,
) -> Optional[PlayerHistory]:
    """The player's last `limit` completed, played observations, oldest first.

    Returns `None` for an athlete with no identity row — never an empty
    history, which means something else. A known athlete with no completed
    game returns an empty `observations` list and `completed_observations = 0`.

    `limit` is clamped at zero; a non-positive window is an empty window, not
    an unbounded one. Nothing here raises for a short history: three games is
    a 20-game window of three games, never padded, reported as such through
    `truncated` and `completed_observations`.

    `season` scopes the window and both counts to one season (rule 5). A
    known athlete with no completed game in it is an empty history, never a
    window borrowed from an earlier season.
    """
    identity = read_identity(warehouse, provider, athlete_id)
    if identity is None:
        return None

    athlete_id = str(athlete_id)
    counts = warehouse.conn.execute(
        _COUNTS, (provider, athlete_id, season, season)).fetchone()
    window = max(int(limit), 0)
    rows = (
        warehouse.conn.execute(
            _SELECT, (provider, athlete_id, season, season, window)).fetchall()
        if window
        else []
    )
    return PlayerHistory(
        identity=identity,
        window=window,
        # The query takes the window off the newest end; the contract hands
        # it back oldest-first.
        observations=[_observation(row) for row in reversed(rows)],
        completed_observations=int(counts["played"] or 0),
        dnp_games=int(counts["dnp"] or 0),
    )


def iter_observed_athletes(
    warehouse: Warehouse, provider: Optional[str] = None, season: Optional[int] = None
) -> List[Tuple[str, str]]:
    """Every `(provider, athlete_id)` with at least one completed observation
    (in `season`, when one is given).

    DNP-only athletes are deliberately included: a player whose every
    appearance is a DNP has a real, publishable history of zero played games,
    and omitting him turns "he has not played" into "we have never heard of
    him".
    """
    sql = (
        "SELECT DISTINCT p.provider, p.athlete_id "
        "FROM courtgeek_player_games p "
        "JOIN games g ON g.game_id = p.game_id "
        + "WHERE (? IS NULL OR p.provider = ?) AND (? IS NULL OR p.season = ?) "
        + "ORDER BY p.provider, p.athlete_id"
    )
    params = (provider, provider, season, season)
    return [(r["provider"], r["athlete_id"]) for r in warehouse.conn.execute(sql, params)]
