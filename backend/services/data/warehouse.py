"""SQLite-backed game warehouse.

The warehouse is the single source of truth for historical NBA data. Every
external source (ESPN scoreboard, ESPN summary/boxscore, ESPN pickcenter odds)
writes canonical rows here, and every model reads features from joins over
these tables — never from the original JSON caches.

Design choices — ported from the sibling soccer project, and the divergences
are deliberate:

* **Pure stdlib `sqlite3`.** No ORM. Inspectable from the `sqlite3` CLI.
* **Idempotent migrations.** `Warehouse.migrate()` is safe on every process
  start.
* **Upsert semantics** keyed on `game_id`, so re-running a loader cannot
  create duplicates.
* **Team identity is ESPN's integer id, not a name.** This is the single
  biggest simplification over the soccer warehouse, which lost months to a
  fuzzy name resolver splitting one club into two rows. The NBA has 30 stable
  franchises and one source; ESPN's `team.id` survives relocations and
  renames (Seattle SuperSonics and Oklahoma City Thunder are both id 25), so
  there is no fuzzy path to get wrong. Names are stored for display and are
  explicitly NOT a join key.
* **`games` is results-only.** A row here is a fact about a game that was
  played. Scheduled-but-unplayed games live in `scheduled_games`. This
  invariant is what lets every consumer — Elo, the margin model, the feature
  builder, the integrity checker — read a row without a null check, and it is
  guarded by `validate_warehouse_integrity`.

Schema
------
* `teams(team_id, espn_id, display_name, abbreviation, conference, division,
   logo, venue_lat, venue_lon, venue_altitude_m)`
* `team_aliases(alias PRIMARY KEY, team_id)` — historical names
  ("Seattle SuperSonics") resolving to the surviving franchise row
* `competitions(competition_id PRIMARY KEY, name, level)`
* `games(game_id PRIMARY KEY, source, competition_id, season, season_type,
   date_utc, home_team_id, away_team_id, home_score, away_score,
   home_q1..home_q4, away_q1..away_q4, overtimes, neutral_site, venue,
   attendance, phase, series_id, plus box-score columns, plus odds columns)`
* `scheduled_games(...)` — same shape, no scores
* `elo_ratings(team_id, date, elo, PRIMARY KEY(team_id, date))`
* `odds_snapshots(game_id, provider, captured_at, ...)` — append-only
* `prediction_snapshots(fixture_uid, generated_at, model_version, ...)`
* `schema_version(version, applied_at)`

CourtGeek player observations — present in the same file so there is one
schema, but read by no forecast path:

* `courtgeek_athletes(provider, athlete_id, guid, display_name, …)`
* `courtgeek_player_games(game_id, provider, athlete_id, team_id, …, pts,
   reb, ast, minutes, source_hash, observed_at, fetched_at)` — statistics
  are nullable so an unpublished value stays distinct from a published zero
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from backend.services.forecast.history import utc

logger = logging.getLogger(__name__)

# The default is unchanged and is what every workflow uses. `HARDWOOD_WAREHOUSE`
# points a local shell at another file — a CourtGeek development copy, say —
# without touching the committed default. Unset in CI and in the daily job,
# so production reads exactly what it always did.
WAREHOUSE_PATH = Path(
    os.environ.get("HARDWOOD_WAREHOUSE")
    or Path(__file__).resolve().parent.parent.parent / "data" / "warehouse.sqlite"
)

# v1: teams/games/scheduled_games/elo_ratings/odds_snapshots.
# v2: prediction_snapshots (append-only forecast provenance).
# v3: playoff_series (the bracket layer's resolved ties).
# v4: courtgeek_athletes/courtgeek_player_games — player observations for the
#     research surfaces. Read by no forecast path; see the comment above their
#     DDL and `test_courtgeek_schema.py::TestModelIsolation`.
# v5: courtgeek_player_game_corrections — the superseded observation, kept
#     when a re-ingest finds a different source hash.
# v6: courtgeek_player_games.source_line_count — how many storable lines the
#     provider published for the game, so completeness is a fact the row
#     carries rather than a guess from how many rows happen to be present.
SCHEMA_VERSION = 6

# Season type ids, ESPN's own. Kept as integers because that is what the
# scoreboard payload carries; named here so no call site writes a bare 2.
SEASON_TYPE_PRESEASON = 1
SEASON_TYPE_REGULAR = 2
SEASON_TYPE_POSTSEASON = 3
SEASON_TYPE_ALLSTAR = 4
SEASON_TYPE_PLAY_IN = 5

SEASON_TYPE_NAMES = {
    SEASON_TYPE_PRESEASON: "preseason",
    SEASON_TYPE_REGULAR: "regular-season",
    SEASON_TYPE_POSTSEASON: "post-season",
    SEASON_TYPE_ALLSTAR: "all-star",
    SEASON_TYPE_PLAY_IN: "play-in",
}

_DDL_STATEMENTS: Tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER NOT NULL,
        applied_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS teams (
        team_id INTEGER PRIMARY KEY AUTOINCREMENT,
        espn_id TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        short_name TEXT,
        abbreviation TEXT,
        conference TEXT,
        division TEXT,
        logo TEXT,
        venue_name TEXT,
        venue_lat REAL,
        venue_lon REAL,
        venue_altitude_m REAL,
        first_seen TEXT,
        last_seen TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS team_aliases (
        alias TEXT PRIMARY KEY,
        team_id INTEGER NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS competitions (
        competition_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        level TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS games (
        game_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        competition_id TEXT NOT NULL REFERENCES competitions(competition_id),
        season INTEGER NOT NULL,
        season_type INTEGER NOT NULL,
        date_utc TEXT NOT NULL,
        home_team_id INTEGER NOT NULL REFERENCES teams(team_id),
        away_team_id INTEGER NOT NULL REFERENCES teams(team_id),
        home_score INTEGER NOT NULL,
        away_score INTEGER NOT NULL,
        home_q1 INTEGER, home_q2 INTEGER, home_q3 INTEGER, home_q4 INTEGER,
        away_q1 INTEGER, away_q2 INTEGER, away_q3 INTEGER, away_q4 INTEGER,
        overtimes INTEGER NOT NULL DEFAULT 0,
        neutral_site INTEGER NOT NULL DEFAULT 0,
        venue TEXT,
        attendance INTEGER,
        phase TEXT,
        series_id TEXT,
        -- Box score, home side
        home_fgm REAL, home_fga REAL, home_fg3m REAL, home_fg3a REAL,
        home_ftm REAL, home_fta REAL, home_oreb REAL, home_dreb REAL,
        home_reb REAL, home_ast REAL, home_stl REAL, home_blk REAL,
        home_tov REAL, home_pf REAL,
        -- Box score, away side
        away_fgm REAL, away_fga REAL, away_fg3m REAL, away_fg3a REAL,
        away_ftm REAL, away_fta REAL, away_oreb REAL, away_dreb REAL,
        away_reb REAL, away_ast REAL, away_stl REAL, away_blk REAL,
        away_tov REAL, away_pf REAL,
        -- Closing market, from ESPN pickcenter. moneyline is AMERICAN odds.
        ml_home REAL, ml_away REAL, spread_home REAL, total_points REAL,
        odds_provider TEXT,
        fetched_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scheduled_games (
        game_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        competition_id TEXT NOT NULL REFERENCES competitions(competition_id),
        season INTEGER NOT NULL,
        season_type INTEGER NOT NULL,
        date_utc TEXT NOT NULL,
        home_team_id INTEGER NOT NULL REFERENCES teams(team_id),
        away_team_id INTEGER NOT NULL REFERENCES teams(team_id),
        neutral_site INTEGER NOT NULL DEFAULT 0,
        venue TEXT,
        phase TEXT,
        series_id TEXT,
        ml_home REAL, ml_away REAL, spread_home REAL, total_points REAL,
        odds_provider TEXT,
        fetched_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS elo_ratings (
        team_id INTEGER NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
        date TEXT NOT NULL,
        elo REAL NOT NULL,
        PRIMARY KEY (team_id, date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS odds_snapshots (
        game_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        captured_at TEXT NOT NULL,
        ml_home REAL, ml_away REAL, spread_home REAL, spread_odds_home REAL,
        spread_odds_away REAL, total_points REAL, over_odds REAL,
        under_odds REAL,
        before_tipoff INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY (game_id, provider, captured_at)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS prediction_snapshots (
        fixture_uid TEXT NOT NULL,
        generated_at TEXT NOT NULL,
        model_version TEXT NOT NULL,
        competition_id TEXT,
        season INTEGER,
        tipoff_utc TEXT,
        home_team TEXT,
        away_team TEXT,
        p_home REAL,
        p_away REAL,
        exp_margin REAL,
        exp_total REAL,
        PRIMARY KEY (fixture_uid, generated_at, model_version)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS playoff_series (
        series_id TEXT PRIMARY KEY,
        competition_id TEXT NOT NULL,
        season INTEGER NOT NULL,
        round_slug TEXT NOT NULL,
        depth INTEGER,
        team_a_id INTEGER REFERENCES teams(team_id),
        team_b_id INTEGER REFERENCES teams(team_id),
        wins_a INTEGER NOT NULL DEFAULT 0,
        wins_b INTEGER NOT NULL DEFAULT 0,
        games_played INTEGER NOT NULL DEFAULT 0,
        best_of INTEGER NOT NULL DEFAULT 7,
        winner_id INTEGER REFERENCES teams(team_id),
        status TEXT NOT NULL DEFAULT 'pending',
        first_game_utc TEXT,
        last_game_utc TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_games_date ON games(date_utc)",
    "CREATE INDEX IF NOT EXISTS idx_games_season ON games(season, season_type)",
    "CREATE INDEX IF NOT EXISTS idx_games_home ON games(home_team_id)",
    "CREATE INDEX IF NOT EXISTS idx_games_away ON games(away_team_id)",
    "CREATE INDEX IF NOT EXISTS idx_games_series ON games(series_id)",
    "CREATE INDEX IF NOT EXISTS idx_sched_date ON scheduled_games(date_utc)",
    "CREATE INDEX IF NOT EXISTS idx_sched_season ON scheduled_games(season, season_type)",
    "CREATE INDEX IF NOT EXISTS idx_elo_date ON elo_ratings(date)",
    """
    -- CourtGeek player observations.
    --
    -- Separate from `games` and prefixed, because these rows are NOT model
    -- input. Nothing under services/prediction or services/ratings may read
    -- them; `test_courtgeek_schema.py::TestModelIsolation` asserts it, which
    -- is the only thing that actually holds the line — the prefix is a
    -- convention, the test is the enforcement.
    --
    -- Identity is the provider's, not ours. `(provider, athlete_id)` mirrors
    -- `AthleteIdentity` in `src/lib/athleteIdentity.ts`, so the same pair
    -- names a player on both sides. ESPN publishes `guid` alongside `id`;
    -- both are recorded because which one survives a trade is not yet known.
    CREATE TABLE IF NOT EXISTS courtgeek_athletes (
        provider TEXT NOT NULL,
        athlete_id TEXT NOT NULL,
        guid TEXT,
        display_name TEXT NOT NULL,
        short_name TEXT,
        first_seen_utc TEXT NOT NULL,
        last_seen_utc TEXT NOT NULL,
        PRIMARY KEY (provider, athlete_id)
    )
    """,
    """
    -- One observed player line in one game.
    --
    -- **Every statistic is nullable and that is the point.** NULL means the
    -- provider published no value; 0 means it published a zero. A DNP has
    -- `did_not_play = 1` and NULL statistics — ESPN sends `stats: []` for
    -- those, so a parser that pads the array to the label count would invent
    -- a line of zeros for a player who never left the bench.
    --
    -- `game_id` deliberately carries NO foreign key to `games`. `games` is
    -- results-only, and a live box score is observed while the game is still
    -- in `scheduled_games`; an FK here would reject exactly the rows FR-07
    -- needs. The game's own identity is denormalised instead, so a player
    -- query never has to guess which table its parent lives in.
    --
    -- `source_hash` is over the provider's athlete entry as received. A
    -- re-ingest whose hash matches is a no-op; one that differs is a
    -- correction, and the row records when it was seen rather than silently
    -- replacing history.
    CREATE TABLE IF NOT EXISTS courtgeek_player_games (
        game_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        athlete_id TEXT NOT NULL,
        team_id INTEGER NOT NULL REFERENCES teams(team_id),
        opponent_team_id INTEGER REFERENCES teams(team_id),
        date_utc TEXT NOT NULL,
        season INTEGER NOT NULL,
        season_type INTEGER NOT NULL,
        did_not_play INTEGER NOT NULL DEFAULT 0
            CHECK (did_not_play IN (0, 1)),
        dnp_reason TEXT,
        starter INTEGER CHECK (starter IS NULL OR starter IN (0, 1)),
        ejected INTEGER CHECK (ejected IS NULL OR ejected IN (0, 1)),
        minutes REAL,
        pts REAL,
        reb REAL,
        ast REAL,
        source TEXT NOT NULL,
        source_hash TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (provider, athlete_id, game_id),
        FOREIGN KEY (provider, athlete_id)
            REFERENCES courtgeek_athletes(provider, athlete_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_series_season ON playoff_series(season, competition_id)",
    # The two read patterns R0 actually has: a player's last N games, and a
    # player's history against one opponent. Neither is servable from the
    # existing index set.
    "CREATE INDEX IF NOT EXISTS idx_cg_player_date ON courtgeek_player_games(provider, athlete_id, date_utc)",
    "CREATE INDEX IF NOT EXISTS idx_cg_player_opponent ON courtgeek_player_games(provider, athlete_id, opponent_team_id, date_utc)",
    """
    -- Superseded player observations. Append-only.
    --
    -- Written only when a re-ingest produces a different `source_hash` for
    -- a line already stored. A first observation is NOT copied here —
    -- `courtgeek_player_games` already holds it, and duplicating every
    -- initial row would double the table to record nothing. The full
    -- history of a line is therefore its correction rows in `revision`
    -- order, followed by the live row in `courtgeek_player_games`.
    --
    -- The key is `(provider, athlete_id, game_id, revision)`, a counter per
    -- line rather than a timestamp. Two corrections detected inside the
    -- same clock tick would collide on a timestamp key; a counter cannot,
    -- and it also gives the versions an unambiguous order.
    --
    -- Every column except the last three is the prior row exactly as it
    -- was persisted, `source_hash` and its local timestamps included, so
    -- the superseded observation can be read back without reference to
    -- the row that replaced it.
    CREATE TABLE IF NOT EXISTS courtgeek_player_game_corrections (
        game_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        athlete_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        team_id INTEGER NOT NULL,
        opponent_team_id INTEGER,
        date_utc TEXT NOT NULL,
        season INTEGER NOT NULL,
        season_type INTEGER NOT NULL,
        did_not_play INTEGER NOT NULL,
        dnp_reason TEXT,
        starter INTEGER,
        ejected INTEGER,
        minutes REAL,
        pts REAL,
        reb REAL,
        ast REAL,
        source TEXT NOT NULL,
        source_hash TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        -- The hash that replaced `source_hash`, so a correction can be
        -- followed forwards without re-deriving it.
        superseded_by_hash TEXT NOT NULL,
        -- `HASH_VERSION` in force when this correction was recorded. It
        -- describes `superseded_by_hash`; the archived `source_hash` was
        -- produced by whichever version wrote it, which the v4 row does
        -- not record.
        hash_version INTEGER NOT NULL,
        -- When the correction was detected here. A local clock, like
        -- `observed_at`: ESPN publishes no per-observation timestamp.
        detected_at TEXT NOT NULL,
        PRIMARY KEY (provider, athlete_id, game_id, revision)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_cg_game ON courtgeek_player_games(game_id)",
    "CREATE INDEX IF NOT EXISTS idx_cg_corrections_game "
    "ON courtgeek_player_game_corrections(game_id)",
)


# Columns added to a table that already exists. `CREATE TABLE IF NOT EXISTS`
# cannot widen one, so an addition goes here and is applied only when absent.
# Every entry must be nullable: an existing row has no value for it.
_COLUMN_ADDITIONS: Tuple[Tuple[str, str, str], ...] = (
    ("courtgeek_player_games", "source_line_count", "INTEGER"),
)


# Columns on `games` that a loader may write. Named explicitly so that adding
# a column to the DDL without teaching the writer about it is a visible
# omission rather than a silent NULL.
GAME_COLUMNS: Tuple[str, ...] = (
    "game_id", "source", "competition_id", "season", "season_type", "date_utc",
    "home_team_id", "away_team_id", "home_score", "away_score",
    "home_q1", "home_q2", "home_q3", "home_q4",
    "away_q1", "away_q2", "away_q3", "away_q4",
    "overtimes", "neutral_site", "venue", "attendance", "phase", "series_id",
    "home_fgm", "home_fga", "home_fg3m", "home_fg3a", "home_ftm", "home_fta",
    "home_oreb", "home_dreb", "home_reb", "home_ast", "home_stl", "home_blk",
    "home_tov", "home_pf",
    "away_fgm", "away_fga", "away_fg3m", "away_fg3a", "away_ftm", "away_fta",
    "away_oreb", "away_dreb", "away_reb", "away_ast", "away_stl", "away_blk",
    "away_tov", "away_pf",
    "ml_home", "ml_away", "spread_home", "total_points", "odds_provider",
    "fetched_at",
)

SCHEDULED_COLUMNS: Tuple[str, ...] = (
    "game_id", "source", "competition_id", "season", "season_type", "date_utc",
    "home_team_id", "away_team_id", "neutral_site", "venue", "phase",
    "series_id", "ml_home", "ml_away", "spread_home", "total_points",
    "odds_provider", "fetched_at",
)


@dataclass
class GameRow:
    """One played game, canonicalised.

    `home_score`/`away_score` are required and non-null by construction —
    see the module docstring on why `games` is results-only.
    """

    game_id: str
    source: str
    competition_id: str
    season: int
    season_type: int
    date_utc: str
    home_team_id: int
    away_team_id: int
    home_score: int
    away_score: int
    extra: Dict[str, Any] = field(default_factory=dict)

    def as_params(self) -> Dict[str, Any]:
        row: Dict[str, Any] = {c: None for c in GAME_COLUMNS}
        row.update(
            game_id=self.game_id,
            source=self.source,
            competition_id=self.competition_id,
            season=self.season,
            season_type=self.season_type,
            date_utc=self.date_utc,
            home_team_id=self.home_team_id,
            away_team_id=self.away_team_id,
            home_score=self.home_score,
            away_score=self.away_score,
            overtimes=0,
            neutral_site=0,
            fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        for key, value in self.extra.items():
            if key in row:
                row[key] = value
            else:  # a typo in a loader is a bug, not a column to invent
                raise KeyError(f"{key!r} is not a column on `games`")
        return row


@dataclass
class ScheduledGameRow:
    """One drawn-but-unplayed game."""

    game_id: str
    source: str
    competition_id: str
    season: int
    season_type: int
    date_utc: str
    home_team_id: int
    away_team_id: int
    extra: Dict[str, Any] = field(default_factory=dict)

    def as_params(self) -> Dict[str, Any]:
        row: Dict[str, Any] = {c: None for c in SCHEDULED_COLUMNS}
        row.update(
            game_id=self.game_id,
            source=self.source,
            competition_id=self.competition_id,
            season=self.season,
            season_type=self.season_type,
            date_utc=self.date_utc,
            home_team_id=self.home_team_id,
            away_team_id=self.away_team_id,
            neutral_site=0,
            fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        for key, value in self.extra.items():
            if key in row:
                row[key] = value
            else:
                raise KeyError(f"{key!r} is not a column on `scheduled_games`")
        return row


class Warehouse:
    """Thin, synchronous wrapper around the SQLite game warehouse."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else WAREHOUSE_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()

    # ---------------------------------------------------------------- conn

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(str(self.path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            self._local.conn = conn
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.conn
        nested = conn.in_transaction
        # Loader methods transact independently. Savepoints let a whole
        # refresh roll them back together, including team registration.
        conn.execute("SAVEPOINT warehouse_write" if nested else "BEGIN")
        try:
            yield conn
            if nested:
                conn.execute("RELEASE SAVEPOINT warehouse_write")
            else:
                conn.commit()
        except Exception:
            if nested:
                conn.execute("ROLLBACK TO SAVEPOINT warehouse_write")
                conn.execute("RELEASE SAVEPOINT warehouse_write")
            else:
                conn.rollback()
            raise

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    # ------------------------------------------------------------ migrate

    def migrate(self) -> int:
        with self.transaction() as conn:
            for stmt in _DDL_STATEMENTS:
                conn.execute(stmt)
            for table, column, decl in _COLUMN_ADDITIONS:
                existing = {
                    r["name"] for r in conn.execute(f"PRAGMA table_info({table})")
                }
                if existing and column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
            row = conn.execute(
                "SELECT MAX(version) AS v FROM schema_version"
            ).fetchone()
            current = row["v"] if row and row["v"] is not None else 0
            if current < SCHEMA_VERSION:
                conn.execute(
                    "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                    (
                        SCHEMA_VERSION,
                        datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    ),
                )
        return SCHEMA_VERSION

    # -------------------------------------------------------------- teams

    def upsert_team(
        self,
        espn_id: str,
        display_name: str,
        *,
        short_name: Optional[str] = None,
        abbreviation: Optional[str] = None,
        conference: Optional[str] = None,
        division: Optional[str] = None,
        logo: Optional[str] = None,
        venue_name: Optional[str] = None,
        seen: Optional[str] = None,
    ) -> int:
        """Insert or update a franchise, keyed on ESPN's stable team id.

        Only non-None arguments overwrite an existing value. A later
        scoreboard row carrying `"Inter"`-style short names must not blank
        out the conference a standings pull established.
        """
        espn_id = str(espn_id)
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT team_id FROM teams WHERE espn_id = ?", (espn_id,)
            ).fetchone()
            if existing is None:
                cur = conn.execute(
                    """
                    INSERT INTO teams (espn_id, display_name, short_name,
                        abbreviation, conference, division, logo, venue_name,
                        first_seen, last_seen)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    (espn_id, display_name, short_name, abbreviation,
                     conference, division, logo, venue_name, seen, seen),
                )
                team_id = int(cur.lastrowid)
                conn.execute(
                    "INSERT OR IGNORE INTO team_aliases (alias, team_id) VALUES (?, ?)",
                    (_norm(display_name), team_id),
                )
                return team_id

            team_id = int(existing["team_id"])
            sets, params = [], []
            for col, val in (
                ("display_name", display_name),
                ("short_name", short_name),
                ("abbreviation", abbreviation),
                ("conference", conference),
                ("division", division),
                ("logo", logo),
                ("venue_name", venue_name),
            ):
                if val is not None:
                    sets.append(f"{col} = ?")
                    params.append(val)
            if seen:
                sets.append(
                    "first_seen = CASE WHEN first_seen IS NULL OR first_seen > ? "
                    "THEN ? ELSE first_seen END"
                )
                params.extend([seen, seen])
                sets.append(
                    "last_seen = CASE WHEN last_seen IS NULL OR last_seen < ? "
                    "THEN ? ELSE last_seen END"
                )
                params.extend([seen, seen])
            if sets:
                params.append(team_id)
                conn.execute(
                    f"UPDATE teams SET {', '.join(sets)} WHERE team_id = ?", params
                )
            if display_name:
                conn.execute(
                    "INSERT OR IGNORE INTO team_aliases (alias, team_id) VALUES (?, ?)",
                    (_norm(display_name), team_id),
                )
            return team_id

    def team_id_for_espn(self, espn_id: str) -> Optional[int]:
        row = self.conn.execute(
            "SELECT team_id FROM teams WHERE espn_id = ?", (str(espn_id),)
        ).fetchone()
        return int(row["team_id"]) if row else None

    def team_id_for_name(self, name: str) -> Optional[int]:
        """Resolve a display name through the alias table only.

        Deliberately exact-after-normalisation: there is no fuzzy path,
        because with 30 franchises and one source there is nothing a fuzzy
        match could buy that an alias row cannot, and a wrong merge here
        would corrupt a franchise's entire record.
        """
        row = self.conn.execute(
            "SELECT team_id FROM team_aliases WHERE alias = ?", (_norm(name),)
        ).fetchone()
        return int(row["team_id"]) if row else None

    def add_alias(self, alias: str, team_id: int) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO team_aliases (alias, team_id) VALUES (?, ?)",
                (_norm(alias), team_id),
            )

    def teams(self) -> List[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM teams ORDER BY display_name"))

    # ------------------------------------------------------- competitions

    def upsert_competition(
        self, competition_id: str, name: str, level: Optional[str] = None
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO competitions (competition_id, name, level)
                VALUES (?,?,?)
                ON CONFLICT(competition_id) DO UPDATE SET name=excluded.name,
                    level=COALESCE(excluded.level, competitions.level)
                """,
                (competition_id, name, level),
            )

    # -------------------------------------------------------------- games

    def upsert_games(self, rows: Iterable[GameRow]) -> int:
        rows = list(rows)
        if not rows:
            return 0
        cols = ", ".join(GAME_COLUMNS)
        placeholders = ", ".join(f":{c}" for c in GAME_COLUMNS)
        # COALESCE on update so a scoreboard pass (no box score) cannot blank
        # the box score a later summary pass wrote. Score and date always win
        # from the newest row — a corrected final is a correction.
        updates = ", ".join(
            f"{c}=excluded.{c}"
            if c in {"home_score", "away_score", "date_utc", "season_type",
                     "source", "fetched_at"}
            else f"{c}=COALESCE(excluded.{c}, games.{c})"
            for c in GAME_COLUMNS
            if c != "game_id"
        )
        sql = (
            f"INSERT INTO games ({cols}) VALUES ({placeholders}) "
            f"ON CONFLICT(game_id) DO UPDATE SET {updates}"
        )
        with self.transaction() as conn:
            conn.executemany(sql, [r.as_params() for r in rows])
        return len(rows)

    def upsert_scheduled(self, rows: Iterable[ScheduledGameRow]) -> int:
        rows = list(rows)
        if not rows:
            return 0
        cols = ", ".join(SCHEDULED_COLUMNS)
        placeholders = ", ".join(f":{c}" for c in SCHEDULED_COLUMNS)
        updates = ", ".join(
            f"{c}=excluded.{c}" for c in SCHEDULED_COLUMNS if c != "game_id"
        )
        sql = (
            f"INSERT INTO scheduled_games ({cols}) VALUES ({placeholders}) "
            f"ON CONFLICT(game_id) DO UPDATE SET {updates}"
        )
        with self.transaction() as conn:
            conn.executemany(sql, [r.as_params() for r in rows])
        return len(rows)

    def drop_scheduled(self, game_ids: Sequence[str]) -> int:
        """Remove scheduled rows for games that now have a result.

        A game that has been played must not appear in both tables: every
        consumer of `scheduled_games` treats a row there as "still to come",
        and a stale one puts a played game back into the remaining fixture
        list and double-counts it in the season simulation.
        """
        if not game_ids:
            return 0
        with self.transaction() as conn:
            cur = conn.executemany(
                "DELETE FROM scheduled_games WHERE game_id = ?",
                [(g,) for g in game_ids],
            )
        return cur.rowcount if cur.rowcount and cur.rowcount > 0 else len(game_ids)

    def prune_played_from_scheduled(self) -> int:
        with self.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM scheduled_games WHERE game_id IN (SELECT game_id FROM games)"
            )
            return cur.rowcount or 0

    def iter_games(
        self,
        *,
        seasons: Optional[Sequence[int]] = None,
        season_types: Optional[Sequence[int]] = (SEASON_TYPE_REGULAR,),
        since: Optional[str] = None,
        until: Optional[str] = None,
        competition_id: Optional[str] = None,
    ) -> Iterator[sqlite3.Row]:
        """Yield played games in chronological order.

        Ordering is `(date_utc, game_id)` and every caller that slices the
        result positionally must use this same ordering. The soccer project
        lost a whole benchmark to a split that re-sorted by a different key
        and then indexed positionally into the original.
        """
        where, params = ["1=1"], []
        if seasons:
            where.append(f"season IN ({','.join('?' * len(seasons))})")
            params.extend(seasons)
        if season_types:
            where.append(f"season_type IN ({','.join('?' * len(season_types))})")
            params.extend(season_types)
        if since:
            where.append("date_utc >= ?")
            params.append(since)
        if until:
            where.append("date_utc <= ?")
            params.append(until)
        if competition_id:
            where.append("competition_id = ?")
            params.append(competition_id)
        sql = (
            f"SELECT * FROM games WHERE {' AND '.join(where)} "
            f"ORDER BY date_utc, game_id"
        )
        yield from self.conn.execute(sql, params)

    def iter_scheduled(
        self,
        *,
        seasons: Optional[Sequence[int]] = None,
        season_types: Optional[Sequence[int]] = None,
        since: Optional[str] = None,
    ) -> Iterator[sqlite3.Row]:
        where, params = ["1=1"], []
        if seasons:
            where.append(f"season IN ({','.join('?' * len(seasons))})")
            params.extend(seasons)
        if season_types:
            where.append(f"season_type IN ({','.join('?' * len(season_types))})")
            params.extend(season_types)
        if since:
            where.append("date_utc >= ?")
            params.append(since)
        sql = (
            f"SELECT * FROM scheduled_games WHERE {' AND '.join(where)} "
            f"ORDER BY date_utc, game_id"
        )
        yield from self.conn.execute(sql, params)

    # ---------------------------------------------------------------- elo

    def write_elo(self, rows: Iterable[Tuple[int, str, float]]) -> int:
        rows = list(rows)
        if not rows:
            return 0
        with self.transaction() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO elo_ratings (team_id, date, elo) VALUES (?,?,?)",
                rows,
            )
        return len(rows)

    def latest_elo(self, team_id: int, before: Optional[str] = None) -> Optional[float]:
        """The last rating strictly BEFORE `before`.

        Ratings are POST-game values timestamped at tipoff, so "strictly
        earlier" is what makes a feature point-in-time correct. Using `<=`
        here leaks the result of the game being predicted.
        """
        if before:
            row = self.conn.execute(
                "SELECT elo FROM elo_ratings WHERE team_id = ? AND date < ? "
                "ORDER BY date DESC LIMIT 1",
                (team_id, before),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT elo FROM elo_ratings WHERE team_id = ? "
                "ORDER BY date DESC LIMIT 1",
                (team_id,),
            ).fetchone()
        return float(row["elo"]) if row else None

    # ------------------------------------------------- forecast provenance

    def record_predictions(self, rows: Iterable[Dict[str, Any]]) -> int:
        """Append what the model said, before the game was played.

        **These rows retain the claim history behind a live record.** The
        committed first-forecast log is its separate durable safeguard.
        `game_forecasts.json` is overwritten
        every morning, so without these rows the record of what was claimed
        in advance survives exactly one day. Everything else could be
        recomputed later from the corpus — and a recomputed forecast is a
        backtest by this project's own definition, however carefully it is
        done.

        Append-only and idempotent: the primary key is
        `(fixture_uid, generated_at, model_version)`, so re-running the
        publisher with identical stored values leaves its row untouched. A
        conflicting payload under that key fails and rolls back the whole
        batch. A run an hour later adds a second observation of the same
        fixture. That is wanted — the drift between them shows how it moves as
        tip-off approaches, and `earliest_predictions` takes the first.
        """
        prepared = [
            (
                str(row["fixture_uid"]),
                str(row["generated_at"]),
                str(row["model_version"]),
                row.get("competition_id"),
                row.get("season"),
                row.get("tipoff_utc"),
                row.get("home_team"),
                row.get("away_team"),
                _as_float(row.get("p_home")),
                _as_float(row.get("p_away")),
                _as_float(row.get("exp_margin")),
                _as_float(row.get("exp_total")),
            )
            for row in rows
        ]
        if not prepared:
            return 0
        columns = (
            "fixture_uid", "generated_at", "model_version", "competition_id",
            "season", "tipoff_utc", "home_team", "away_team", "p_home", "p_away",
            "exp_margin", "exp_total",
        )
        # IS compares NULLs safely and applies the column's SQLite affinity,
        # so an identical retry of e.g. season="2027" matches stored INTEGER 2027.
        identical = "SELECT 1 FROM prediction_snapshots WHERE " + " AND ".join(
            f"{column} IS ?" for column in columns
        )
        with self.transaction() as conn:
            for values in prepared:
                inserted = conn.execute(
                    "INSERT INTO prediction_snapshots ("
                    "fixture_uid, generated_at, model_version, competition_id, "
                    "season, tipoff_utc, home_team, away_team, p_home, p_away, "
                    "exp_margin, exp_total) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT (fixture_uid, generated_at, model_version) DO NOTHING",
                    values,
                )
                # Insert first to acquire the writer lock before checking a
                # duplicate. Conflicts within this batch take the same path.
                if inserted.rowcount == 0:
                    if conn.execute(identical, values).fetchone() is None:
                        raise ValueError("Refusing to rewrite an immutable prediction snapshot")
        return len(prepared)

    def earliest_predictions(
        self, season: Optional[int] = None
    ) -> List[sqlite3.Row]:
        """The FIRST forecast published for each fixture, strictly pre-tipoff.

        Strictly: `generated_at < tipoff_utc`. A snapshot written after the
        ball went up is not a forecast, and on a day when the publisher runs
        late that distinction is the whole difference between a live record
        and a fraud. Rows with no tipoff recorded are dropped for the same
        reason — an unknown tipoff cannot be shown to precede anything.

        The earliest is taken rather than the latest because it is the
        hardest number to be right about: it is the one published furthest
        from the game, with the least information, and it is the one nobody
        can accuse of having crept toward the market as the line moved.

        Compare timezone-aware UTC instants at microsecond precision. Equal
        publication instants break ties by model_version, then the original
        timestamp spelling; neither is a claim about model quality. Invalid
        dates/probabilities are excluded before selection, never deleted. The
        original sqlite3.Row shape and stored timestamps are returned unchanged.
        """
        sql = "SELECT * FROM prediction_snapshots"
        params: List[Any] = []
        if season is not None:
            sql += " WHERE season = ?"
            params.append(season)
        first: Dict[str, Tuple[Tuple[datetime, str, str], datetime, sqlite3.Row]] = {}
        for row in self.conn.execute(sql, params):
            try:
                generated, tipoff = utc(row["generated_at"]), utc(row["tipoff_utc"])
            except (ValueError, TypeError, OverflowError):
                continue
            if generated >= tipoff:
                continue
            p_home = _as_float(row["p_home"])
            if p_home is None or not 0 <= p_home <= 1:
                continue
            if row["p_away"] is not None:
                p_away = _as_float(row["p_away"])
                # Both outcomes, when present, must form a binary probability
                # distribution. Allow the publisher's decimal rounding.
                if (p_away is None or not 0 <= p_away <= 1
                        or abs(p_home + p_away - 1) > 1e-6):
                    continue
            key = (generated, row["model_version"], row["generated_at"])
            previous = first.get(row["fixture_uid"])
            if previous is None or key < previous[0]:
                first[row["fixture_uid"]] = (key, tipoff, row)
        # Stream all snapshots, retain only one winner per fixture, and keep
        # the existing tipoff/fixture ordering using actual tipoff instants.
        return [item[2] for item in sorted(
            first.values(), key=lambda item: (item[1], item[2]["fixture_uid"])
        )]

    def record_odds(self, rows: Iterable[Dict[str, Any]]) -> int:
        """A price, as it stood at a named moment.

        Written by the publisher alongside every forecast so that closing
        line value has something to measure FROM. CLV compares the price
        available when the call was made against the price at the close; with
        only the closing price stored there is nothing to compare and the
        value surface can never be scored at all.
        """
        prepared = [
            (
                str(row["game_id"]),
                str(row["provider"]),
                str(row["captured_at"]),
                _as_float(row.get("ml_home")),
                _as_float(row.get("ml_away")),
                _as_float(row.get("spread_home")),
                _as_float(row.get("total_points")),
                1 if row.get("before_tipoff", True) else 0,
            )
            for row in rows
        ]
        if not prepared:
            return 0
        with self.transaction() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO odds_snapshots ("
                "game_id, provider, captured_at, ml_home, ml_away, "
                "spread_home, total_points, before_tipoff) "
                "VALUES (?,?,?,?,?,?,?,?)",
                prepared,
            )
        return len(prepared)

    def earliest_odds(self, provider: str = "publish") -> Dict[str, sqlite3.Row]:
        """The first captured price per game, keyed by game id."""
        rows = self.conn.execute(
            """
            SELECT o.* FROM odds_snapshots AS o
            JOIN (
                SELECT game_id, MIN(captured_at) AS first_at
                  FROM odds_snapshots
                 WHERE provider = ? AND before_tipoff = 1
                 GROUP BY game_id
            ) AS f
              ON f.game_id = o.game_id AND f.first_at = o.captured_at
            WHERE o.provider = ?
            """,
            (provider, provider),
        )
        return {str(row["game_id"]): row for row in rows}

    # ------------------------------------------------------------- counts

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for table in (
            "teams", "competitions", "games", "scheduled_games",
            "elo_ratings", "odds_snapshots", "prediction_snapshots",
            "playoff_series",
        ):
            try:
                row = self.conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                out[table] = int(row["n"])
            except sqlite3.OperationalError:
                out[table] = 0
        return out

    def season_summary(self) -> List[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT season, season_type, COUNT(*) AS games,
                       COUNT(ml_home) AS priced,
                       MIN(date_utc) AS first, MAX(date_utc) AS last
                FROM games GROUP BY season, season_type
                ORDER BY season, season_type
                """
            )
        )


def _as_float(value: Any) -> Optional[float]:
    """Coerce to float, or None. **Never to zero.**

    A missing price and a price of zero are different facts, and the second
    one is not a price at all. Every consumer downstream reads NULL as
    "absent" and would read 0.0 as "even money".
    """
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _norm(name: str) -> str:
    """Normalise a franchise name for the alias table.

    Lowercase, collapse whitespace, drop punctuation. Deliberately does NOT
    strip city or nickname tokens: `Los Angeles Lakers` and `Los Angeles
    Clippers` share a city and must never collide.
    """
    import re
    import unicodedata

    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


_warehouse: Optional[Warehouse] = None


def get_warehouse(path: Optional[Path] = None) -> Warehouse:
    global _warehouse
    if _warehouse is None or (path is not None and Path(path) != _warehouse.path):
        _warehouse = Warehouse(path)
        _warehouse.migrate()
    return _warehouse
