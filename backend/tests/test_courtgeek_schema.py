"""The CourtGeek player tables: shape, constraints, and the model boundary.

These tables exist so the research surfaces (L3/L5/L10, opponent history) can
read persisted player lines. They are not model input, and the project's
rule — "no player-level anything feeds a probability" — is a claim about
code, not about SQL. `TestModelIsolation` is what makes it checkable.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from backend.services.data.warehouse import SCHEMA_VERSION, Warehouse

CG_TABLES = ("courtgeek_athletes", "courtgeek_player_games",
             "courtgeek_player_game_corrections")

# Everything that computes or feeds a forecast. A new module here is a
# deliberate addition, not something to discover by accident.
MODEL_PATHS = (
    "backend/services/prediction",
    "backend/services/ratings",
    "backend/services/simulation",
    "backend/services/playoffs",
    "backend/services/forecast",
)

ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.fixture()
def warehouse(tmp_path) -> Warehouse:
    wh = Warehouse(tmp_path / "test.sqlite")
    wh.migrate()
    return wh


def _team(warehouse: Warehouse, team_id: int = 1) -> int:
    with warehouse.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO teams (team_id, espn_id, display_name, abbreviation) "
            "VALUES (?, ?, ?, ?)",
            (team_id, str(team_id), f"Team {team_id}", f"T{team_id}"),
        )
    return team_id


def _athlete(warehouse: Warehouse, athlete_id: str = "3157465") -> str:
    with warehouse.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO courtgeek_athletes "
            "(provider, athlete_id, guid, display_name, short_name, first_seen_utc, last_seen_utc) "
            "VALUES ('espn', ?, 'g-1', 'A Player', 'A. Player', "
            "'2026-10-27T00:00:00+00:00', '2026-10-27T00:00:00+00:00')",
            (athlete_id,),
        )
    return athlete_id


def _line(warehouse: Warehouse, **over):
    row = {
        "game_id": "401909876",
        "provider": "espn",
        "athlete_id": "3157465",
        "team_id": 1,
        "opponent_team_id": None,
        "date_utc": "2026-10-27T02:00:00+00:00",
        "season": 2027,
        "season_type": 2,
        "did_not_play": 0,
        "dnp_reason": None,
        "starter": 1,
        "ejected": 0,
        "minutes": 34.0,
        "pts": 21.0,
        "reb": 7.0,
        "ast": 4.0,
        "source": "espn:summary",
        "source_hash": "abc123",
        "observed_at": "2026-10-27T05:00:00+00:00",
        "fetched_at": "2026-10-27T05:00:01+00:00",
    }
    row.update(over)
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with warehouse.transaction() as conn:
        conn.execute(
            f"INSERT INTO courtgeek_player_games ({cols}) VALUES ({marks})",
            tuple(row.values()),
        )
    return row


def _table_names(warehouse: Warehouse) -> set:
    return {r["name"] for r in warehouse.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def _populate(warehouse: Warehouse) -> None:
    """Rows in the tables a migration must not disturb."""
    _team(warehouse, 1)
    _team(warehouse, 2)
    with warehouse.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO competitions (competition_id, name, level) "
            "VALUES ('nba', 'NBA', 'league')"
        )
        conn.execute(
            "INSERT INTO games (game_id, source, competition_id, season, "
            "season_type, date_utc, home_team_id, away_team_id, home_score, "
            "away_score, fetched_at) VALUES ('g-upgrade', 'espn', 'nba', 2027, 2, "
            "'2026-10-20T02:00:00+00:00', 1, 2, 101, 99, "
            "'2026-10-20T05:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO odds_snapshots (game_id, provider, captured_at, ml_home, "
            "ml_away, before_tipoff) VALUES ('g-upgrade', 'espn', "
            "'2026-10-20T01:00:00+00:00', -140, 120, 1)"
        )
        conn.execute(
            "INSERT INTO prediction_snapshots (fixture_uid, generated_at, "
            "model_version, competition_id, season, tipoff_utc, home_team, "
            "away_team, p_home, p_away, exp_margin, exp_total) VALUES "
            "('g-upgrade', '2026-10-20T00:00:00+00:00', 'test', 'nba', 2027, "
            "'2026-10-20T02:00:00+00:00', 'Team 1', 'Team 2', 0.58, 0.42, 2.5, 220.0)"
        )


class TestMigration:
    def test_tables_are_created(self, warehouse):
        names = {
            r["name"]
            for r in warehouse.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert set(CG_TABLES) <= names

    def test_version_matches_the_constant(self, warehouse):
        assert SCHEMA_VERSION == 6
        assert warehouse.conn.execute(
            "SELECT MAX(version) FROM schema_version"
        ).fetchone()[0] == SCHEMA_VERSION

    def test_repeatable(self, warehouse):
        """Re-migrating is a no-op, and does not stack version rows forever."""
        before = warehouse.conn.execute(
            "SELECT COUNT(*) FROM schema_version"
        ).fetchone()[0]
        assert warehouse.migrate() == warehouse.migrate() == SCHEMA_VERSION
        after = warehouse.conn.execute(
            "SELECT COUNT(*) FROM schema_version"
        ).fetchone()[0]
        assert before == after

    def test_indexes_exist(self, warehouse):
        names = {
            r["name"]
            for r in warehouse.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            )
        }
        assert {"idx_cg_player_date", "idx_cg_player_opponent", "idx_cg_game"} <= names

    def test_applies_to_a_populated_warehouse_without_touching_it(self, tmp_path):
        """A v3 database keeps every row and every existing table definition."""
        old = Warehouse(tmp_path / "old.sqlite")
        old.migrate()
        _team(old, 1)
        with old.transaction() as conn:
            conn.execute(
                "INSERT INTO competitions (competition_id, name, level) "
                "VALUES ('nba', 'NBA', 1)"
            )
            conn.execute(
                "INSERT INTO games (game_id, source, competition_id, season, season_type, "
                "date_utc, home_team_id, away_team_id, home_score, away_score, fetched_at) "
                "VALUES ('g1', 'espn', 'nba', 2027, 2, '2026-10-27T02:00:00+00:00', "
                "1, 1, 101, 99, '2026-10-27T05:00:00+00:00')"
            )
        before = {
            r["name"]: r["sql"]
            for r in old.conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table'"
            )
            if not r["name"].startswith("courtgeek_")
        }
        games_before = old.conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]

        old.migrate()

        after = {
            r["name"]: r["sql"]
            for r in old.conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table'"
            )
            if not r["name"].startswith("courtgeek_")
        }
        assert after == before, "an existing table definition changed"
        assert old.conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == games_before


class TestUpgradePaths:
    """v6 must land on the schema versions that actually exist: a v3 database
    written before the CourtGeek tables, and a v4 one written before
    corrections existed.

    **Both fixtures are built in `tmp_path`, never from
    `backend/data/warehouse.sqlite`.** That file is mutable derived data and
    anything opening it through `get_warehouse()` migrates it on the spot
    (`warehouse.py:1122-1127`), so a test asserting it predates the current
    schema destroys its own premise the first time any script runs — which is
    exactly what happened. A fixture states the version it is testing instead
    of hoping a local file still happens to have it.

    **What the fixtures do not reproduce:** they are built from the CURRENT
    DDL and then taken back a version, so the table definitions they preserve
    are today's, not the bytes an older release wrote. They prove the
    migration is data-preserving and repeatable over a populated database;
    they do not prove it against DDL this code has never generated.
    """

    def _v3(self, path) -> Warehouse:
        """A v3 database: populated, and predating the CourtGeek tables."""
        wh = Warehouse(path)
        wh.migrate()
        _populate(wh)
        with wh.transaction() as conn:
            for table in CG_TABLES:
                conn.execute(f"DROP TABLE {table}")
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version, applied_at) "
                         "VALUES (3, '2026-10-20T00:00:00+00:00')")
        wh.close()
        return Warehouse(path)

    def _v4(self, path) -> Warehouse:
        """A v4 database, built by taking the current one back to it."""
        wh = Warehouse(path)
        wh.migrate()
        with wh.transaction() as conn:
            conn.execute("DROP TABLE courtgeek_player_game_corrections")
            conn.execute("ALTER TABLE courtgeek_player_games "
                         "DROP COLUMN source_line_count")
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version, applied_at) "
                         "VALUES (4, '2026-10-27T00:00:00+00:00')")
        wh.close()
        return Warehouse(path)

    def test_upgrade_from_v4(self, tmp_path):
        wh = self._v4(tmp_path / "v4.sqlite")
        assert wh.conn.execute(
            "SELECT MAX(version) FROM schema_version").fetchone()[0] == 4
        assert "source_line_count" not in self._columns(wh)
        assert wh.migrate() == SCHEMA_VERSION
        assert wh.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_game_corrections").fetchone()[0] == 0
        assert "source_line_count" in self._columns(wh)
        assert wh.conn.execute(
            "SELECT MAX(version) FROM schema_version").fetchone()[0] == SCHEMA_VERSION

    def _columns(self, wh) -> set:
        return {r["name"] for r in wh.conn.execute(
            "PRAGMA table_info(courtgeek_player_games)")}

    def test_the_added_column_is_nullable_for_existing_rows(self, tmp_path):
        """An ALTER on a populated table must not need a value per row."""
        wh = self._v4(tmp_path / "v4.sqlite")
        _team(wh); _athlete(wh); _line(wh)
        wh.migrate()
        assert wh.conn.execute(
            "SELECT source_line_count FROM courtgeek_player_games").fetchone()[0] is None

    def test_column_addition_is_repeatable(self, tmp_path):
        wh = Warehouse(tmp_path / "x.sqlite")
        wh.migrate(); wh.migrate(); wh.migrate()
        cols = [r["name"] for r in wh.conn.execute(
            "PRAGMA table_info(courtgeek_player_games)")]
        assert cols.count("source_line_count") == 1

    def test_upgrade_from_v4_keeps_existing_player_rows(self, tmp_path):
        """The new column appears; every value already there is untouched."""
        wh = self._v4(tmp_path / "v4.sqlite")
        _team(wh)
        _athlete(wh)
        _line(wh)
        shared = ", ".join(sorted(self._columns(wh)))
        before = [tuple(r) for r in wh.conn.execute(
            f"SELECT {shared} FROM courtgeek_player_games")]
        wh.migrate()
        after = [tuple(r) for r in wh.conn.execute(
            f"SELECT {shared} FROM courtgeek_player_games")]
        assert after == before

    def test_upgrade_from_a_populated_v3_database(self, tmp_path):
        """v3 -> v6 over real rows: every count, every existing table
        definition and the file's own integrity survive it."""
        wh = self._v3(tmp_path / "v3.sqlite")

        start = wh.conn.execute(
            "SELECT MAX(version) FROM schema_version").fetchone()[0]
        assert start == 3 < SCHEMA_VERSION
        assert not set(CG_TABLES) & _table_names(wh), "v3 predates these tables"
        counts = {t: wh.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("games", "teams", "odds_snapshots",
                            "prediction_snapshots")}
        assert all(counts.values()), "the fixture must have rows to preserve"
        definitions = {r["name"]: r["sql"] for r in wh.conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table'")}

        assert wh.migrate() == SCHEMA_VERSION
        wh.migrate()  # repeatable

        assert wh.conn.execute(
            "SELECT MAX(version) FROM schema_version").fetchone()[0] == SCHEMA_VERSION
        assert {t: wh.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in counts} == counts
        after = {r["name"]: r["sql"] for r in wh.conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table'")}
        assert all(after[n] == sql for n, sql in definitions.items())
        assert set(CG_TABLES) <= set(after)
        assert {"idx_cg_player_date", "idx_cg_player_opponent", "idx_cg_game"} <= {
            r["name"] for r in wh.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'")}
        assert "source_line_count" in self._columns(wh)
        assert wh.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    def test_upgrade_from_v3_keeps_the_rows_readable_and_constrained(self, tmp_path):
        """A v3 upgrade must leave usable tables, not just present ones."""
        wh = self._v3(tmp_path / "v3.sqlite")
        wh.migrate()
        _athlete(wh)
        _line(wh)
        row = wh.conn.execute(
            "SELECT * FROM courtgeek_player_games").fetchone()
        assert (row["pts"], row["source_line_count"]) == (21.0, None)
        # The FK and the CHECK arrived with the tables, not merely their names.
        with pytest.raises(sqlite3.IntegrityError):
            _line(wh, game_id="g-orphan", athlete_id="404404404")
        with pytest.raises(sqlite3.IntegrityError):
            _line(wh, game_id="g-bad-flag", did_not_play=2)

    def test_the_local_warehouse_is_not_a_test_fixture(self):
        """The regression this class is named for. A test that reads
        `backend/data/warehouse.sqlite` passes or fails on whichever scripts
        have run on this machine, and silently stops testing anything once
        one of them migrates it."""
        source = Path(__file__).read_text()
        # The names may be DISCUSSED — the docstrings above explain why they
        # are not used — so a mention is allowed only inside backticks, where
        # it is prose. Code that opened the file would carry none. Each
        # needle is split so these lines are not themselves matches.
        for needle in ("warehouse" + ".sqlite", "WAREHOUSE" + "_PATH"):
            assert all(
                "`" in line for line in source.splitlines() if needle in line
            ), f"a test in this module reaches for {needle}"


class TestNullability:
    def test_missing_stays_null_and_zero_stays_zero(self, warehouse):
        _team(warehouse)
        _athlete(warehouse)
        _line(warehouse, game_id="g-missing", pts=None, reb=0.0, ast=None, minutes=0.0)
        row = warehouse.conn.execute(
            "SELECT pts, reb, ast, minutes FROM courtgeek_player_games WHERE game_id='g-missing'"
        ).fetchone()
        assert row["pts"] is None
        assert row["ast"] is None
        assert row["reb"] == 0.0
        assert row["minutes"] == 0.0

    def test_dnp_carries_reason_and_null_statistics(self, warehouse):
        _team(warehouse)
        _athlete(warehouse)
        _line(
            warehouse, game_id="g-dnp", did_not_play=1, dnp_reason="COACH'S DECISION",
            starter=0, minutes=None, pts=None, reb=None, ast=None,
        )
        row = warehouse.conn.execute(
            "SELECT * FROM courtgeek_player_games WHERE game_id='g-dnp'"
        ).fetchone()
        assert row["did_not_play"] == 1
        assert row["dnp_reason"] == "COACH'S DECISION"
        assert row["pts"] is None, "a DNP must never round-trip as a zero"

    def test_did_not_play_rejects_a_non_boolean(self, warehouse):
        _team(warehouse)
        _athlete(warehouse)
        with pytest.raises(sqlite3.IntegrityError):
            _line(warehouse, game_id="g-bad", did_not_play=2)


class TestConstraints:
    def test_one_row_per_player_per_game(self, warehouse):
        _team(warehouse)
        _athlete(warehouse)
        _line(warehouse)
        with pytest.raises(sqlite3.IntegrityError):
            _line(warehouse, pts=99.0)

    def test_the_same_player_may_appear_in_two_games(self, warehouse):
        _team(warehouse)
        _athlete(warehouse)
        _line(warehouse, game_id="g-1")
        _line(warehouse, game_id="g-2")
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_games"
        ).fetchone()[0] == 2

    def test_unknown_athlete_is_refused(self, warehouse):
        _team(warehouse)
        with pytest.raises(sqlite3.IntegrityError):
            _line(warehouse, athlete_id="not-registered")

    def test_unknown_team_is_refused(self, warehouse):
        _athlete(warehouse)
        with pytest.raises(sqlite3.IntegrityError):
            _line(warehouse, team_id=9999)

    def test_a_live_game_absent_from_games_is_accepted(self, warehouse):
        """`games` is results-only; a live box score is observed before the
        game lands there, so `game_id` must not be a foreign key into it."""
        _team(warehouse)
        _athlete(warehouse)
        _line(warehouse, game_id="401909877-in-progress")
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_games "
            "WHERE game_id='401909877-in-progress'"
        ).fetchone()[0] == 1

    def test_athlete_identity_is_per_provider(self, warehouse):
        with warehouse.transaction() as conn:
            for provider in ("espn", "other"):
                conn.execute(
                    "INSERT INTO courtgeek_athletes (provider, athlete_id, display_name, "
                    "first_seen_utc, last_seen_utc) VALUES (?, '1', 'A', 't', 't')",
                    (provider,),
                )
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_athletes"
        ).fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError):
            with warehouse.transaction() as conn:
                conn.execute(
                    "INSERT INTO courtgeek_athletes (provider, athlete_id, display_name, "
                    "first_seen_utc, last_seen_utc) VALUES ('espn', '1', 'A', 't', 't')"
                )


class TestModelIsolation:
    """The rule is "no player-level anything feeds a probability". It holds
    because nothing on a forecast path names these tables — so check that."""

    def test_no_model_module_references_the_courtgeek_tables(self):
        offenders = []
        for rel in MODEL_PATHS:
            for path in sorted((ROOT / rel).rglob("*.py")):
                text = path.read_text()
                for table in CG_TABLES:
                    if table in text:
                        offenders.append(f"{path.relative_to(ROOT)} names {table}")
        assert not offenders, (
            "a forecast path reads CourtGeek player data: " + "; ".join(offenders)
        )

    def test_no_model_module_selects_player_statistics(self):
        """Catches a table renamed out from under the check above."""
        offenders = []
        for rel in MODEL_PATHS:
            for path in sorted((ROOT / rel).rglob("*.py")):
                if "courtgeek" in path.read_text().lower():
                    offenders.append(str(path.relative_to(ROOT)))
        assert not offenders, f"forecast path mentions CourtGeek: {offenders}"

    def test_the_feature_builder_column_set_is_unchanged(self):
        """The new tables must not widen what a loader may write to `games`."""
        from backend.services.data import warehouse as wh

        assert not any(
            c.startswith("cg_") or "player" in c for c in wh.GAME_COLUMNS
        ), "a player column leaked into the games writer"
