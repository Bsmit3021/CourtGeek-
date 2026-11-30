"""The player-history read contract.

Every fixture here is synthetic. The cases are the ones that silently produce
a wrong answer rather than an error: a history shorter than the window, a DNP
that could enter the window as a zero, a NULL statistic that could become a
zero, an unknown athlete that could look like a player with no games, and a
window sliced off the wrong end of the ordering.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from backend.scripts import build_player_history as script
from backend.scripts.build_player_history import build
from backend.services.data import player_features
from backend.services.data.player_history import (
    MAX_WINDOW,
    WINDOWS,
    iter_observed_athletes,
    read_player_history,
)
from backend.services.data.warehouse import Warehouse

ATHLETE = "900000001"


@pytest.fixture(autouse=True)
def _season_2027(monkeypatch):
    """Every fixture here is season 2027. Pin the publisher's season so these
    tests do not start failing when the real clock rolls over in July."""
    monkeypatch.setattr(script, "current_season", lambda: 2027)


@pytest.fixture()
def warehouse(tmp_path) -> Warehouse:
    wh = Warehouse(tmp_path / "test.sqlite")
    wh.migrate()
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO competitions (competition_id, name, level) "
            "VALUES ('nba', 'NBA', 'league')"
        )
        for team_id, name, abbr in ((1, "Team One", "ONE"), (2, "Team Two", "TWO")):
            conn.execute(
                "INSERT INTO teams (team_id, espn_id, display_name, abbreviation) "
                "VALUES (?, ?, ?, ?)",
                (team_id, str(team_id), name, abbr),
            )
        conn.execute(
            "INSERT INTO courtgeek_athletes (provider, athlete_id, guid, display_name, "
            "short_name, first_seen_utc, last_seen_utc) VALUES "
            "('espn', ?, 'g-1', 'QA Guard', 'Q. Guard', ?, ?)",
            (ATHLETE, "2026-10-01T00:00:00+00:00", "2026-10-20T00:00:00+00:00"),
        )
    return wh


def _completed_game(wh: Warehouse, game_id: str, day: int, *, home: int = 1) -> str:
    """A played game, i.e. a row in results-only `games`."""
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO games (game_id, source, competition_id, season, season_type, "
            "date_utc, home_team_id, away_team_id, home_score, away_score, fetched_at) "
            "VALUES (?, 'espn', 'nba', 2027, 2, ?, ?, ?, 100, 95, ?)",
            (game_id, f"2026-10-{day:02d}T00:00:00+00:00", home,
             2 if home == 1 else 1, "2026-10-20T00:00:00+00:00"),
        )
    return game_id


def _scheduled_game(wh: Warehouse, game_id: str, day: int) -> str:
    """An unfinished game: present in `scheduled_games`, absent from `games`."""
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO scheduled_games (game_id, source, competition_id, season, "
            "season_type, date_utc, home_team_id, away_team_id, fetched_at) "
            "VALUES (?, 'espn', 'nba', 2027, 2, ?, 1, 2, ?)",
            (game_id, f"2026-10-{day:02d}T00:00:00+00:00", "2026-10-20T00:00:00+00:00"),
        )
    return game_id


def _line(
    wh: Warehouse,
    game_id: str,
    day: int,
    *,
    athlete_id: str = ATHLETE,
    dnp: bool = False,
    pts=10.0,
    reb=4.0,
    ast=2.0,
    minutes=30.0,
    team_id: int = 1,
    opponent_team_id=2,
) -> None:
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, "
            "team_id, opponent_team_id, date_utc, season, season_type, did_not_play, "
            "dnp_reason, starter, ejected, minutes, pts, reb, ast, source, source_hash, "
            "observed_at, fetched_at, source_line_count) VALUES "
            "(?, 'espn', ?, ?, ?, ?, 2027, 2, ?, ?, 1, 0, ?, ?, ?, ?, 'espn:summary', "
            "?, ?, ?, 27)",
            (
                game_id, athlete_id, team_id, opponent_team_id,
                f"2026-10-{day:02d}T00:00:00+00:00",
                int(dnp), "DNP-Coach's Decision" if dnp else None,
                None if dnp else minutes,
                None if dnp else pts,
                None if dnp else reb,
                None if dnp else ast,
                f"hash-{game_id}-{athlete_id}",
                "2026-10-20T00:00:00+00:00", "2026-10-20T00:00:00+00:00",
            ),
        )


def _played(wh: Warehouse, count: int, *, first_day: int = 1) -> None:
    for i in range(count):
        day = first_day + i
        _completed_game(wh, f"g{day:02d}", day)
        _line(wh, f"g{day:02d}", day, pts=float(10 + i))


# ------------------------------------------------------------------ ordering


def test_window_is_the_newest_games_returned_oldest_first(warehouse):
    _played(warehouse, 12)
    history = read_player_history(warehouse, "espn", ATHLETE, 10)

    dates = [o.date_utc for o in history.observations]
    assert dates == sorted(dates), "observations are not in chronological order"
    # Days 3..12 — the newest ten of twelve, not the first ten.
    assert [o.game_id for o in history.observations] == [
        f"g{d:02d}" for d in range(3, 13)
    ]
    assert history.observations[-1].pts == 21.0
    assert history.truncated is True
    assert history.completed_observations == 12


@pytest.mark.parametrize("window", WINDOWS)
def test_each_served_window_takes_the_last_n(warehouse, window):
    _played(warehouse, 24)
    history = read_player_history(warehouse, "espn", ATHLETE, window)
    assert len(history.observations) == window
    assert history.observations[-1].game_id == "g24"
    assert history.observations[0].game_id == f"g{25 - window:02d}"
    assert history.window == window


def test_ties_on_date_are_broken_deterministically(warehouse):
    """Two games at the same instant must not reorder between calls."""
    for game_id in ("gB", "gA"):
        _completed_game(warehouse, game_id, 5)
        _line(warehouse, game_id, 5)
    first = read_player_history(warehouse, "espn", ATHLETE, 1)
    second = read_player_history(warehouse, "espn", ATHLETE, 1)
    assert [o.game_id for o in first.observations] == ["gB"]
    assert [o.game_id for o in second.observations] == ["gB"]


# ------------------------------------------------------------ short history


def test_a_history_shorter_than_the_window_is_not_padded(warehouse):
    _played(warehouse, 3)
    history = read_player_history(warehouse, "espn", ATHLETE, 10)
    assert len(history.observations) == 3
    assert history.completed_observations == 3
    assert history.truncated is False, "a complete short history is not truncated"


def test_a_single_game_is_a_valid_history(warehouse):
    _played(warehouse, 1)
    history = read_player_history(warehouse, "espn", ATHLETE, 5)
    assert [o.pts for o in history.observations] == [10.0]
    assert history.identity.display_name == "QA Guard"


# --------------------------------------------------------------- DNP and gaps


def test_dnp_rows_are_excluded_from_the_window_but_counted(warehouse):
    _completed_game(warehouse, "g01", 1)
    _line(warehouse, "g01", 1, pts=20.0)
    for day in (2, 3):
        _completed_game(warehouse, f"g{day:02d}", day)
        _line(warehouse, f"g{day:02d}", day, dnp=True)
    _completed_game(warehouse, "g04", 4)
    _line(warehouse, "g04", 4, pts=14.0)

    history = read_player_history(warehouse, "espn", ATHLETE, 5)
    assert [o.game_id for o in history.observations] == ["g01", "g04"]
    assert [o.pts for o in history.observations] == [20.0, 14.0]
    assert history.completed_observations == 2
    assert history.dnp_games == 2, "an excluded DNP must still be reported"


def test_a_dnp_never_enters_the_window_as_zero(warehouse):
    """The failure this guards: three DNPs halving an L5 scoring average."""
    _played(warehouse, 5)
    for day in (6, 7, 8):
        _completed_game(warehouse, f"g{day:02d}", day)
        _line(warehouse, f"g{day:02d}", day, dnp=True)

    history = read_player_history(warehouse, "espn", ATHLETE, 5)
    assert all(o.pts is not None and o.pts > 0 for o in history.observations)
    assert len(history.observations) == 5
    assert history.dnp_games == 3


def test_an_all_dnp_player_has_an_empty_played_history(warehouse):
    _completed_game(warehouse, "g01", 1)
    _line(warehouse, "g01", 1, dnp=True)
    history = read_player_history(warehouse, "espn", ATHLETE, 10)
    assert history.observations == []
    assert history.completed_observations == 0
    assert history.dnp_games == 1
    assert history.truncated is False
    # Still publishable: "has not played" is not "unknown".
    assert iter_observed_athletes(warehouse) == [("espn", ATHLETE)]


# ------------------------------------------------------------ missing values


def test_a_missing_statistic_stays_missing(warehouse):
    _completed_game(warehouse, "g01", 1)
    _line(warehouse, "g01", 1, pts=12.0, reb=None, ast=None, minutes=None)
    observation = read_player_history(warehouse, "espn", ATHLETE, 5).observations[0]
    assert observation.pts == 12.0
    assert observation.minutes is None
    assert observation.reb is None
    assert observation.ast is None


def test_a_published_zero_is_not_a_missing_value(warehouse):
    _completed_game(warehouse, "g01", 1)
    _line(warehouse, "g01", 1, pts=0.0, reb=0.0, ast=0.0, minutes=0.0)
    observation = read_player_history(warehouse, "espn", ATHLETE, 5).observations[0]
    assert (observation.pts, observation.reb, observation.ast) == (0.0, 0.0, 0.0)
    assert observation.minutes == 0.0


def test_a_missing_opponent_does_not_invent_one(warehouse):
    _completed_game(warehouse, "g01", 1)
    _line(warehouse, "g01", 1, opponent_team_id=None)
    observation = read_player_history(warehouse, "espn", ATHLETE, 5).observations[0]
    assert observation.opponent_team_id is None
    assert observation.opponent is None
    assert observation.opponent_abbreviation is None


# -------------------------------------------------------------- empty results


def test_an_unknown_athlete_is_none_not_an_empty_history(warehouse):
    assert read_player_history(warehouse, "espn", "404404404", 10) is None
    # Same number, different provider, different person.
    assert read_player_history(warehouse, "nba", ATHLETE, 10) is None


def test_a_known_athlete_with_no_completed_game_is_empty(warehouse):
    history = read_player_history(warehouse, "espn", ATHLETE, 10)
    assert history is not None
    assert history.observations == []
    assert (history.completed_observations, history.dnp_games) == (0, 0)
    assert history.truncated is False
    assert iter_observed_athletes(warehouse) == []


def test_an_unfinished_game_is_not_history(warehouse):
    """A line observed while the game is still scheduled must not be served."""
    _played(warehouse, 2)
    _scheduled_game(warehouse, "live01", 9)
    _line(warehouse, "live01", 9, pts=31.0)

    history = read_player_history(warehouse, "espn", ATHLETE, 10)
    assert [o.game_id for o in history.observations] == ["g01", "g02"]
    assert history.completed_observations == 2


def test_a_non_positive_window_is_an_empty_window(warehouse):
    _played(warehouse, 3)
    for limit in (0, -5):
        history = read_player_history(warehouse, "espn", ATHLETE, limit)
        assert history.observations == []
        assert history.completed_observations == 3
        assert history.truncated is True


# ------------------------------------------------- identity and provenance


def test_identity_provenance_and_orientation_travel_with_the_observation(warehouse):
    _completed_game(warehouse, "g01", 1, home=1)
    _line(warehouse, "g01", 1)
    _completed_game(warehouse, "g02", 2, home=2)
    _line(warehouse, "g02", 2)

    history = read_player_history(warehouse, "espn", ATHLETE, 5)
    assert history.identity.as_dict() == {
        "provider": "espn", "athlete_id": ATHLETE, "display_name": "QA Guard",
        "short_name": "Q. Guard", "guid": "g-1",
    }
    assert [o.home for o in history.observations] == [True, False]
    first = history.observations[0]
    assert (first.team, first.team_abbreviation) == ("Team One", "ONE")
    assert (first.opponent, first.opponent_abbreviation) == ("Team Two", "TWO")
    assert first.source == "espn:summary"
    assert first.source_hash == "hash-g01-900000001"
    assert first.observed_at == "2026-10-20T00:00:00+00:00"


def test_the_contract_publishes_no_prediction(warehouse):
    """Observed statistics only — a probability here would be a new claim."""
    _played(warehouse, 1)
    fields = read_player_history(warehouse, "espn", ATHLETE, 5).observations[0].as_dict()
    assert not [k for k in fields if k.startswith(("p_", "exp_", "elo"))]
    assert set(fields) >= {"pts", "reb", "ast", "minutes", "source", "source_hash"}


# ------------------------------------------------------------------ artifact


def test_the_served_contract_is_twenty_and_the_model_windows_are_not(warehouse):
    assert WINDOWS == (3, 5, 10, 20)
    assert MAX_WINDOW == 20
    # The feature pipeline owns its own windows; widening the publication
    # contract must never reach a model input.
    assert player_features.WINDOWS == (3, 5, 10)


@pytest.mark.parametrize("played,shown,truncated",
                         [(1, 1, False), (19, 19, False), (20, 20, False), (21, 20, True)])
def test_the_default_window_serves_up_to_twenty_and_never_pads(
    warehouse, played, shown, truncated
):
    _played(warehouse, played)
    history = read_player_history(warehouse, "espn", ATHLETE)
    assert history.window == 20
    assert len(history.observations) == shown
    assert history.completed_observations == played
    assert history.truncated is truncated


def test_twenty_counts_appearances_not_games_so_a_dnp_takes_no_slot(warehouse):
    _played(warehouse, 22)
    for day in (23, 24):
        _completed_game(warehouse, f"d{day}", day)
        _line(warehouse, f"d{day}", day, dnp=True)
    history = read_player_history(warehouse, "espn", ATHLETE)
    assert [o.game_id for o in history.observations] == [f"g{d:02d}" for d in range(3, 23)]
    assert history.completed_observations == 22
    assert history.dnp_games == 2


# ------------------------------------------------------------------ artifact


def test_the_artifact_is_bounded_by_the_window_and_reports_what_it_omits(warehouse):
    _played(warehouse, 24)
    with warehouse.transaction() as conn:
        conn.execute(
            "INSERT INTO courtgeek_athletes (provider, athlete_id, guid, display_name, "
            "short_name, first_seen_utc, last_seen_utc) VALUES "
            "('espn', '900000002', 'g-2', 'QA Centre', 'Q. Centre', "
            "'2026-10-20T00:00:00+00:00', '2026-10-20T00:00:00+00:00')"
        )
    _completed_game(warehouse, "g90", 20)
    _line(warehouse, "g90", 20, athlete_id="900000002")

    payload = build(warehouse, window=MAX_WINDOW, generated_at="2026-10-28T00:00:00+00:00")
    assert payload["basis"] == "observed"
    assert payload["window_max"] == 20
    assert payload["athletes"] == 2
    # Bounded: 24 played games publish 20 rows, not 24; one game stays one.
    assert payload["observations"] == 21

    entry = payload["players"][f"espn:{ATHLETE}"]
    assert len(entry["observations"]) == 20
    assert entry["completed_observations"] == 24
    assert entry["truncated"] is True
    assert entry["basis"] == "observed"
    assert [o["game_id"] for o in entry["observations"]][0] == "g05"


def test_the_artifact_round_trips_through_json(warehouse):
    import json

    _played(warehouse, 2)
    payload = build(warehouse, generated_at="2026-10-28T00:00:00+00:00")
    assert json.loads(json.dumps(payload)) == payload


# ------------------------------------------------- the publisher reads only


class TestDryRunDoesNotTouchTheSource:
    """`build_player_history` is a reader, and the regression it caused was a
    write: `get_warehouse()` migrates on open, so a `--dry-run` upgraded the
    local warehouse v3 -> v6 and destroyed the premise of a migration test
    that read that file. These tests pin the source database byte-for-byte
    across every path through the script.
    """

    def _as_v3(self, path) -> None:
        """A database predating the CourtGeek tables, as the local one was."""
        wh = Warehouse(path)
        wh.migrate()
        with wh.transaction() as conn:
            for table in ("courtgeek_player_game_corrections",
                          "courtgeek_player_games", "courtgeek_athletes"):
                conn.execute(f"DROP TABLE {table}")
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version, applied_at) "
                         "VALUES (3, '2026-10-20T00:00:00+00:00')")
        wh.close()

    def _fingerprint(self, path: Path) -> tuple:
        """Content and schema version — a migration changes both."""
        import hashlib
        import sqlite3 as sq

        conn = sq.connect(f"file:{path}?mode=ro", uri=True)
        try:
            version = conn.execute(
                "SELECT MAX(version) FROM schema_version").fetchone()[0]
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        return hashlib.sha256(path.read_bytes()).hexdigest(), version, tables

    def test_a_dry_run_against_a_v3_database_migrates_nothing(
        self, tmp_path, monkeypatch, caplog
    ):
        source = tmp_path / "v3.sqlite"
        self._as_v3(source)
        monkeypatch.setattr(script, "WAREHOUSE_PATH", source)
        before = self._fingerprint(source)
        assert before[1] == 3

        out_dir = tmp_path / "out"
        code = script.main(["--dry-run", "--out-dir", str(out_dir)])

        assert code == 1, "an unreadable source is reported, not migrated"
        assert "is at schema v3; the player tables arrived in v4" in caplog.text
        assert self._fingerprint(source) == before
        assert not out_dir.exists()

    def test_a_dry_run_against_a_current_database_writes_nothing(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 2)
        warehouse.close()
        source = warehouse.path
        monkeypatch.setattr(script, "WAREHOUSE_PATH", source)
        before = self._fingerprint(source)

        out_dir = tmp_path / "out"
        assert script.main(["--dry-run", "--out-dir", str(out_dir)]) == 0
        assert self._fingerprint(source) == before
        assert not (out_dir / script.FILENAME).exists()

    def test_a_real_publish_writes_the_artifact_and_not_the_source(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 2)
        warehouse.close()
        source = warehouse.path
        monkeypatch.setattr(script, "WAREHOUSE_PATH", source)
        before = self._fingerprint(source)

        out_dir = tmp_path / "out"
        assert script.main(["--out-dir", str(out_dir)]) == 0
        published = json.loads((out_dir / script.FILENAME).read_text())
        assert published["basis"] == "observed"
        assert published["athletes"] == 1
        assert self._fingerprint(source) == before

    def test_an_empty_source_publishes_nothing_and_changes_nothing(
        self, warehouse, tmp_path, monkeypatch
    ):
        warehouse.close()
        monkeypatch.setattr(script, "WAREHOUSE_PATH", warehouse.path)
        before = self._fingerprint(warehouse.path)
        out_dir = tmp_path / "out"
        assert script.main(["--out-dir", str(out_dir)]) == 1
        assert not (out_dir / script.FILENAME).exists()
        assert self._fingerprint(warehouse.path) == before

    def test_a_missing_source_is_reported_not_created(
        self, tmp_path, monkeypatch, caplog
    ):
        missing = tmp_path / "absent.sqlite"
        monkeypatch.setattr(script, "WAREHOUSE_PATH", missing)
        assert script.main(["--dry-run"]) == 1
        assert "no warehouse at" in caplog.text
        assert not missing.exists(), "opening must not create the database"

    def test_the_source_connection_refuses_writes(self, warehouse, tmp_path, monkeypatch):
        """`mode=ro` is the enforcement, not the comment above it."""
        _played(warehouse, 1)
        warehouse.close()
        monkeypatch.setattr(script, "WAREHOUSE_PATH", warehouse.path)
        source = script.ReadOnlySource.open()
        try:
            with pytest.raises(sqlite3.OperationalError):
                source.conn.execute("DELETE FROM courtgeek_player_games")
        finally:
            source.close()


# ------------------------------------------------ the daily publication run


class TestDailyPublication:
    """What the workflow depends on.

    `build_player_history` runs unattended every morning against the restored
    production warehouse, and the artifact it writes is committed and
    deployed. The property that matters is not "it publishes" but **"it never
    replaces a good artifact with a worse one"** — so every failure mode here
    asserts the previous file is still exactly where it was.
    """

    def _publish(self, source: Path, out_dir: Path, monkeypatch, *argv) -> int:
        monkeypatch.setattr(script, "WAREHOUSE_PATH", source)
        return script.main(["--out-dir", str(out_dir), *argv])

    def _artifact(self, out_dir: Path) -> Path:
        return out_dir / script.FILENAME

    # ------------------------------------------------------- the happy path

    def test_a_daily_run_publishes_a_verified_artifact(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 22)
        _completed_game(warehouse, "g90", 25)
        _line(warehouse, "g90", 25, dnp=True)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"

        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0

        payload = json.loads(self._artifact(out_dir).read_text())
        entry = payload["players"][f"espn:{ATHLETE}"]
        # The bounded 20-game contract, the DNP count, attribution and schema
        # metadata all survive the round trip to disk.
        assert payload["window_max"] == 20
        assert len(entry["observations"]) == 20
        assert entry["completed_observations"] == 22
        assert entry["truncated"] is True
        assert entry["dnp_games"] == 1
        assert payload["basis"] == entry["basis"] == "observed"
        assert payload["schema_version"] == 6
        assert {o["source"] for o in entry["observations"]} == {"espn:summary"}
        assert all(o["source_hash"] and o["observed_at"] for o in entry["observations"])

    def test_rerunning_on_unchanged_input_republishes_the_same_observations(
        self, warehouse, tmp_path, monkeypatch
    ):
        """Only the publication timestamp may move."""
        _played(warehouse, 4)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"

        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        first = json.loads(self._artifact(out_dir).read_text())
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        second = json.loads(self._artifact(out_dir).read_text())

        assert {k: v for k, v in first.items() if k != "generated_at"} == {
            k: v for k, v in second.items() if k != "generated_at"
        }

    def test_no_temporary_file_is_left_in_the_tree(
        self, warehouse, tmp_path, monkeypatch
    ):
        """The workflow's `git add` would commit a stray `.tmp` as a file to
        deploy."""
        _played(warehouse, 2)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        assert [p.name for p in out_dir.iterdir()] == [script.FILENAME]

    # ------------------------------------------------------ the source is bad

    def test_a_missing_warehouse_publishes_nothing(self, tmp_path, monkeypatch, caplog):
        out_dir = tmp_path / "courtgeek"
        assert self._publish(tmp_path / "absent.sqlite", out_dir, monkeypatch) == 1
        assert "no warehouse at" in caplog.text
        assert not out_dir.exists()

    def test_an_outdated_schema_publishes_nothing(self, tmp_path, monkeypatch, caplog):
        source = tmp_path / "v3.sqlite"
        TestDryRunDoesNotTouchTheSource()._as_v3(source)
        out_dir = tmp_path / "courtgeek"
        assert self._publish(source, out_dir, monkeypatch) == 1
        assert "arrived in v4" in caplog.text
        assert not out_dir.exists()

    def test_the_published_schema_version_is_the_sources_not_the_codes(
        self, warehouse, tmp_path, monkeypatch
    ):
        """A v5 database published under a v6 stamp is a false claim about
        every row in the file."""
        _played(warehouse, 2)
        with warehouse.transaction() as conn:
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version, applied_at) "
                         "VALUES (5, '2026-10-20T00:00:00+00:00')")
        warehouse.close()
        out_dir = tmp_path / "courtgeek"

        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        assert json.loads(self._artifact(out_dir).read_text())["schema_version"] == 5

    def test_an_invalid_source_publishes_nothing(self, tmp_path, monkeypatch, caplog):
        source = tmp_path / "not-a-database.sqlite"
        source.write_text("this is not a SQLite file")
        out_dir = tmp_path / "courtgeek"
        assert self._publish(source, out_dir, monkeypatch) == 1
        assert "not a readable warehouse" in caplog.text
        assert not out_dir.exists()

    # -------------------------------------- a bad run keeps the good artifact

    def test_an_empty_source_leaves_the_previous_artifact_untouched(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 3)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        good = self._artifact(out_dir).read_bytes()

        empty = tmp_path / "empty.sqlite"
        Warehouse(empty).migrate()
        assert self._publish(empty, out_dir, monkeypatch) == 1
        assert self._artifact(out_dir).read_bytes() == good

    def test_a_shrinking_run_is_refused_and_the_previous_artifact_stays(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        """Fewer athletes than yesterday means the SOURCE lost rows. The
        live artifact is still correct and stays up."""
        _played(warehouse, 3)
        with warehouse.transaction() as conn:
            conn.execute(
                "INSERT INTO courtgeek_athletes (provider, athlete_id, guid, "
                "display_name, short_name, first_seen_utc, last_seen_utc) VALUES "
                "('espn', '900000002', 'g-2', 'QA Centre', 'Q. Centre', "
                "'2026-10-20T00:00:00+00:00', '2026-10-20T00:00:00+00:00')"
            )
        _completed_game(warehouse, "g90", 20)
        _line(warehouse, "g90", 20, athlete_id="900000002")
        warehouse.close()
        out_dir = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        good = json.loads(self._artifact(out_dir).read_text())
        assert good["athletes"] == 2

        # A source that has lost one athlete's rows entirely.
        thin = Warehouse(warehouse.path)
        with thin.transaction() as conn:
            conn.execute(
                "DELETE FROM courtgeek_player_games WHERE athlete_id = '900000002'")
        thin.close()

        assert self._publish(warehouse.path, out_dir, monkeypatch) == 1
        assert "would shrink the published artifact" in caplog.text
        assert json.loads(self._artifact(out_dir).read_text()) == good

        # ...unless somebody says the coverage genuinely went away.
        assert self._publish(warehouse.path, out_dir, monkeypatch, "--allow-shrink") == 0
        assert json.loads(self._artifact(out_dir).read_text())["athletes"] == 1

    def test_a_first_publication_has_nothing_to_shrink(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 1)
        warehouse.close()
        assert self._publish(warehouse.path, tmp_path / "courtgeek", monkeypatch) == 0

    def test_a_failed_write_leaves_the_previous_artifact_untouched(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        _played(warehouse, 3)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        good = self._artifact(out_dir).read_bytes()

        def explode(*args, **kwargs):
            raise OSError("no space left on device")

        monkeypatch.setattr(Path, "write_text", explode)
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 1
        monkeypatch.undo()
        assert "previous artifact left in place" in caplog.text
        assert self._artifact(out_dir).read_bytes() == good

    def test_an_unverifiable_write_never_reaches_the_published_path(
        self, warehouse, tmp_path, monkeypatch
    ):
        """The verify runs on the temporary file, so a corrupt write is
        caught while the good artifact is still the one on disk."""
        _played(warehouse, 3)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0
        good = self._artifact(out_dir).read_bytes()

        monkeypatch.setattr(script.json, "dumps", lambda *a, **k: "{truncated")
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 1
        monkeypatch.undo()
        assert self._artifact(out_dir).read_bytes() == good
        assert [p.name for p in out_dir.iterdir()] == [script.FILENAME]

    def test_verify_rejects_an_artifact_that_is_not_what_was_built(self, tmp_path):
        path = tmp_path / "player_history.json"
        payload = {"generated_at": "x", "schema_version": 6, "basis": "observed",
                   "window_max": 10, "athletes": 1, "observations": 2,
                   "players": {"espn:1": {}}}
        path.write_text(json.dumps({**payload, "athletes": 2}))
        with pytest.raises(script.SourceUnreadable, match="does not match"):
            script.verify(path, payload)
        path.write_text("{not json")
        with pytest.raises(script.SourceUnreadable, match="missing or unparseable"):
            script.verify(path, payload)

    # ------------------------------------------- the frontend reads it back

    def test_the_published_artifact_is_shaped_for_the_frontend_reader(
        self, warehouse, tmp_path, monkeypatch
    ):
        """The keys `src/lib/courtgeekPlayerHistory.ts` indexes by name."""
        _played(warehouse, 2)
        warehouse.close()
        out_dir = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out_dir, monkeypatch) == 0

        payload = json.loads(self._artifact(out_dir).read_text())
        assert set(payload) == {"generated_at", "schema_version", "basis",
                                "window_max", "athletes", "observations", "players"}
        key = f"espn:{ATHLETE}"
        assert key in payload["players"], "the reader keys on provider:athlete_id"
        entry = payload["players"][key]
        assert set(entry) == {"identity", "window", "basis", "completed_observations",
                              "dnp_games", "truncated", "observations"}
        assert set(entry["identity"]) == {"provider", "athlete_id", "display_name",
                                          "short_name", "guid"}
        assert set(entry["observations"][0]) == {
            "game_id", "date_utc", "season", "season_type", "team_id", "team",
            "team_abbreviation", "opponent_team_id", "opponent",
            "opponent_abbreviation", "home", "starter", "ejected", "minutes",
            "pts", "reb", "ast", "source", "source_hash", "observed_at"}


# ------------------------------------------------- audited retraction shrink


class TestRetractionShrink:
    """The publisher's one exception to "never shrink": a removal that is an
    audited retraction in the source, and nothing else."""

    OTHER = "900000002"

    def _publish(self, source, out_dir, monkeypatch, *argv):
        monkeypatch.setattr(script, "WAREHOUSE_PATH", source)
        return script.main(["--out-dir", str(out_dir), *argv])

    def _read(self, out_dir):
        return json.loads((out_dir / script.FILENAME).read_text())

    def _other_athlete(self, wh):
        with wh.transaction() as conn:
            conn.execute(
                "INSERT INTO courtgeek_athletes (provider, athlete_id, guid, "
                "display_name, short_name, first_seen_utc, last_seen_utc) VALUES "
                "('espn', ?, 'g-2', 'QA Centre', 'Q. Centre', "
                "'2026-10-01T00:00:00+00:00', '2026-10-20T00:00:00+00:00')",
                (self.OTHER,))

    def _retract(self, wh, game_id, athlete_id=ATHLETE):
        from backend.services.data.player_ingest import Retraction, apply_retractions
        conn = wh.conn
        # These fixtures stamp 27 lines on a one-row game; make the game whole
        # so the retraction's completeness check is the real one.
        n = conn.execute("SELECT COUNT(*) FROM courtgeek_player_games "
                         "WHERE game_id = ?", (game_id,)).fetchone()[0]
        conn.execute("UPDATE courtgeek_player_games SET source_line_count = ? "
                     "WHERE game_id = ?", (n, game_id))
        conn.commit()
        row = conn.execute(
            "SELECT source_hash FROM courtgeek_player_games "
            "WHERE game_id = ? AND athlete_id = ?", (game_id, athlete_id)).fetchone()
        r = Retraction(game_id, "espn", athlete_id, row[0], "participation_unconfirmed")
        assert apply_retractions(wh, (r,)) == {r: "retracted"}

    def _shared_game(self, wh, game_id, day):
        _completed_game(wh, game_id, day)
        _line(wh, game_id, day)
        _line(wh, game_id, day, athlete_id=self.OTHER)

    def test_only_the_retracted_observation_leaves_and_it_publishes(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        self._other_athlete(warehouse)
        for day in (1, 2):
            self._shared_game(warehouse, f"s{day}", day)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        before = self._read(out)
        assert before["observations"] == 4

        self._retract(warehouse, "s1")
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        after = self._read(out)
        assert after["observations"] == 3 and after["athletes"] == 2
        assert [o["game_id"] for o in after["players"][f"espn:{ATHLETE}"]["observations"]] == ["s2"]
        assert after["players"][f"espn:{self.OTHER}"] == {
            **before["players"][f"espn:{self.OTHER}"]}
        assert "every removed observation is an audited retraction" in caplog.text

    def test_a_retraction_cannot_carry_another_missing_row_through(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        self._other_athlete(warehouse)
        for day in (1, 2):
            self._shared_game(warehouse, f"s{day}", day)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        good = self._read(out)

        self._retract(warehouse, "s1")
        warehouse.conn.execute(
            "DELETE FROM courtgeek_player_games WHERE game_id = 's2' AND athlete_id = ?",
            (self.OTHER,))
        warehouse.conn.commit()
        assert self._publish(warehouse.path, out, monkeypatch) == 1
        assert f"espn:{self.OTHER} game s2" in caplog.text
        assert self._read(out) == good

    def test_a_shrink_without_any_retraction_is_still_refused(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 3)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        good = self._read(out)
        warehouse.conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g02'")
        warehouse.conn.commit()
        assert self._publish(warehouse.path, out, monkeypatch) == 1
        assert self._read(out) == good

    def test_a_window_slide_beside_a_retraction_is_accepted(
        self, warehouse, tmp_path, monkeypatch
    ):
        """ATHLETE has a full window and plays again (oldest slides out);
        OTHER's only played game is retracted. Net shrink of one."""
        self._other_athlete(warehouse)
        _played(warehouse, 20)
        _completed_game(warehouse, "o1", 5, home=2)
        _line(warehouse, "o1", 5, athlete_id=self.OTHER, team_id=2, opponent_team_id=1)
        _completed_game(warehouse, "o2", 6, home=2)
        _line(warehouse, "o2", 6, athlete_id=self.OTHER, team_id=2,
              opponent_team_id=1, dnp=True)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        assert self._read(out)["observations"] == 21

        _played(warehouse, 1, first_day=21)
        self._retract(warehouse, "o1", self.OTHER)
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        after = self._read(out)
        assert after["observations"] == 20
        mine = [o["game_id"] for o in after["players"][f"espn:{ATHLETE}"]["observations"]]
        assert mine == [f"g{d:02d}" for d in range(2, 22)]
        assert after["players"][f"espn:{self.OTHER}"]["observations"] == []
        assert after["players"][f"espn:{self.OTHER}"]["dnp_games"] == 1

    def test_widening_a_ten_game_artifact_keeps_every_published_row(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 22)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch, "--window", "10") == 0
        before = self._read(out)["players"][f"espn:{ATHLETE}"]["observations"]
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        after = self._read(out)
        rows = after["players"][f"espn:{ATHLETE}"]["observations"]
        assert after["window_max"] == 20 and len(rows) == 20
        assert rows[-10:] == before

    def test_narrowing_a_twenty_game_artifact_is_refused(
        self, warehouse, tmp_path, monkeypatch
    ):
        """An older publisher run against a widened file cannot shrink it."""
        _played(warehouse, 22)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        good = self._read(out)
        assert self._publish(warehouse.path, out, monkeypatch, "--window", "10") == 1
        assert self._read(out) == good

    def test_allow_shrink_is_unchanged(self, warehouse, tmp_path, monkeypatch):
        _played(warehouse, 3)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        warehouse.conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g02'")
        warehouse.conn.commit()
        assert self._publish(warehouse.path, out, monkeypatch, "--allow-shrink") == 0
        assert self._read(out)["observations"] == 2


# ---------------------------------------------------------- season isolation


def _season_line(wh, game_id, season, date, *, athlete_id=ATHLETE, team_id=1,
                 opponent_team_id=2, dnp=False, pts=10.0, minutes=30.0):
    """A completed game and one line in an arbitrary ESPN season."""
    with wh.transaction() as conn:
        if not conn.execute("SELECT 1 FROM games WHERE game_id = ?", (game_id,)).fetchone():
            conn.execute(
                "INSERT INTO games (game_id, source, competition_id, season, season_type, "
                "date_utc, home_team_id, away_team_id, home_score, away_score, fetched_at) "
                "VALUES (?, 'espn', 'nba', ?, 2, ?, ?, ?, 100, 95, ?)",
                (game_id, season, date, team_id, opponent_team_id, date))
        conn.execute(
            "INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, team_id, "
            "opponent_team_id, date_utc, season, season_type, did_not_play, dnp_reason, "
            "starter, ejected, minutes, pts, reb, ast, source, source_hash, observed_at, "
            "fetched_at, source_line_count) VALUES (?, 'espn', ?, ?, ?, ?, ?, 2, ?, ?, 1, 0, "
            "?, ?, 4, 2, 'espn:summary', ?, ?, ?, 27)",
            (game_id, athlete_id, team_id, opponent_team_id, date, season, int(dnp),
             "COACH'S DECISION" if dnp else None, None if dnp else minutes,
             None if dnp else pts, f"hash-{game_id}-{athlete_id}", date, date))


def _history(wh, season=2027):
    h = read_player_history(wh, "espn", ATHLETE, 10, season=season)
    return [o.game_id for o in h.observations], h.completed_observations, h.dnp_games


class TestSeasonIsolation:
    """L3/L5/L10 and the played/DNP counts describe the CURRENT season only, so
    backfilling earlier seasons for other surfaces cannot change them."""

    def _earlier_seasons(self, wh):
        """Twelve played games and two DNPs in 2025 and 2026, newer in id
        order and many enough to fill a window on their own."""
        for i in range(6):
            _season_line(wh, f"p25{i}", 2025, f"2025-01-{10 + i:02d}T00:00:00+00:00")
            _season_line(wh, f"p26{i}", 2026, f"2026-03-{10 + i:02d}T00:00:00+00:00")
        _season_line(wh, "p25dnp", 2025, "2025-02-01T00:00:00+00:00", dnp=True)
        _season_line(wh, "p26dnp", 2026, "2026-04-01T00:00:00+00:00", dnp=True)

    def test_earlier_seasons_never_enter_the_window_or_the_counts(self, warehouse):
        _played(warehouse, 3)
        _completed_game(warehouse, "g90", 20)
        _line(warehouse, "g90", 20, dnp=True)
        before = _history(warehouse)
        self._earlier_seasons(warehouse)
        # Three played games is an L10 of three, not three topped up with 2026.
        assert _history(warehouse) == before == (["g01", "g02", "g03"], 3, 1)

    def test_unscoped_reads_still_see_the_whole_corpus(self, warehouse):
        _played(warehouse, 3)
        self._earlier_seasons(warehouse)
        whole = read_player_history(warehouse, "espn", ATHLETE, 10)
        assert whole.completed_observations == 15 and whole.dnp_games == 2

    def test_zero_and_missing_stay_distinct_within_the_season(self, warehouse):
        _completed_game(warehouse, "g01", 1)
        _line(warehouse, "g01", 1, pts=0.0)
        _completed_game(warehouse, "g02", 2)
        _line(warehouse, "g02", 2, pts=None)
        self._earlier_seasons(warehouse)
        pts = [o.pts for o in read_player_history(warehouse, "espn", ATHLETE, 10, season=2027).observations]
        assert pts == [0.0, None]

    def test_a_traded_player_keeps_one_identity_and_only_this_seasons_team(self, warehouse):
        # Last season for team 2 against team 1; this season for team 1.
        _season_line(warehouse, "t26", 2026, "2026-02-01T00:00:00+00:00",
                     team_id=2, opponent_team_id=1)
        _played(warehouse, 2)
        h = read_player_history(warehouse, "espn", ATHLETE, 10, season=2027)
        assert h.identity.athlete_id == ATHLETE and h.identity.guid == "g-1"
        assert {o.team_id for o in h.observations} == {1}
        assert [o.game_id for o in h.observations] == ["g01", "g02"]

    def test_the_artifact_is_unchanged_by_a_historical_backfill(self, warehouse):
        _played(warehouse, 12)
        _completed_game(warehouse, "g90", 20)
        _line(warehouse, "g90", 20, dnp=True)
        before = build(warehouse, season=2027, generated_at="t")
        self._earlier_seasons(warehouse)
        # An athlete seen only in earlier seasons is not listed either.
        warehouse.conn.execute(
            "INSERT INTO courtgeek_athletes (provider, athlete_id, display_name, "
            "first_seen_utc, last_seen_utc) VALUES ('espn', '77', 'Old Timer', 'x', 'x')")
        warehouse.conn.commit()
        _season_line(warehouse, "p26x", 2026, "2026-03-20T00:00:00+00:00", athlete_id="77")
        assert build(warehouse, season=2027, generated_at="t") == before

    def test_before_the_first_game_athletes_are_listed_with_empty_histories(self, warehouse):
        _played(warehouse, 4)
        payload = build(warehouse, season=2028, generated_at="t")
        entry = payload["players"][f"espn:{ATHLETE}"]
        assert payload["observations"] == 0 and payload["athletes"] == 1
        assert entry["observations"] == [] and entry["completed_observations"] == 0
        assert entry["dnp_games"] == 0 and entry["truncated"] is False

    def test_early_season_lists_only_athletes_who_have_appeared(self, warehouse):
        _played(warehouse, 4)  # season 2027
        _season_line(warehouse, "n1", 2028, "2027-10-21T00:00:00+00:00",
                     athlete_id=ATHLETE)
        payload = build(warehouse, season=2028, generated_at="t")
        assert list(payload["players"]) == [f"espn:{ATHLETE}"]
        assert [o["game_id"] for o in payload["players"][f"espn:{ATHLETE}"]["observations"]] == ["n1"]

    def test_the_current_season_comes_from_espn_numbering_not_the_calendar(self):
        from datetime import datetime, timezone
        from backend.services.espn.client import current_season
        assert current_season(datetime(2026, 11, 4, tzinfo=timezone.utc)) == 2027
        assert current_season(datetime(2027, 6, 30, tzinfo=timezone.utc)) == 2027
        assert current_season(datetime(2027, 7, 1, tzinfo=timezone.utc)) == 2028


class TestSeasonRolloverGuard:
    """The shrink guard accepts removals explained by a season change and
    still refuses everything else."""

    def _publish(self, source, out_dir, monkeypatch, *argv):
        monkeypatch.setattr(script, "WAREHOUSE_PATH", source)
        return script.main(["--out-dir", str(out_dir), *argv])

    def _read(self, out_dir):
        return json.loads((out_dir / script.FILENAME).read_text())

    def _other(self, wh, athlete_id="900000002"):
        wh.conn.execute(
            "INSERT INTO courtgeek_athletes (provider, athlete_id, display_name, "
            "first_seen_utc, last_seen_utc) VALUES ('espn', ?, 'QA Wing', 'x', 'x')",
            (athlete_id,))
        wh.conn.commit()
        return athlete_id

    def test_rollover_publishes_empty_histories_then_the_new_season(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        other = self._other(warehouse)
        _played(warehouse, 22)
        _completed_game(warehouse, "o1", 3, home=2)
        _line(warehouse, "o1", 3, athlete_id=other, team_id=2, opponent_team_id=1)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        assert self._read(out)["observations"] == 21

        # 1 July: season 2028, nothing played. Every 2027 game leaves.
        assert self._publish(warehouse.path, out, monkeypatch, "--season", "2028") == 0
        summer = self._read(out)
        assert summer["athletes"] == 2 and summer["observations"] == 0
        assert "removals from seasons before 2028" in caplog.text

        # Opening night: only ATHLETE plays. OTHER's empty entry leaves.
        _season_line(warehouse, "n1", 2028, "2027-10-21T00:00:00+00:00")
        assert self._publish(warehouse.path, out, monkeypatch, "--season", "2028") == 0
        night = self._read(out)
        assert night["athletes"] == 1 and night["observations"] == 1

    def test_a_current_season_loss_is_still_refused(self, warehouse, tmp_path, monkeypatch, caplog):
        _played(warehouse, 3)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        published = (out / script.FILENAME).read_bytes()
        warehouse.conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g02'")
        warehouse.conn.commit()
        assert self._publish(warehouse.path, out, monkeypatch) == 1
        assert (out / script.FILENAME).read_bytes() == published
        assert "game g02" in caplog.text

    def test_a_season_change_cannot_carry_a_current_season_loss(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        """A cross-season artifact (what the unscoped publisher wrote) is
        cleaned up without --allow-shrink, but only if nothing else is lost."""
        _played(warehouse, 3)
        _season_line(warehouse, "p26", 2026, "2026-03-01T00:00:00+00:00")
        out = tmp_path / "courtgeek"
        out.mkdir()
        old = build(warehouse, generated_at="old")  # unscoped: 4 observations
        assert old["observations"] == 4
        (out / script.FILENAME).write_text(json.dumps(old))
        warehouse.conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'g02'")
        warehouse.conn.commit()
        assert self._publish(warehouse.path, out, monkeypatch) == 1
        assert json.loads((out / script.FILENAME).read_text()) == old
        assert "game g02" in caplog.text and "game p26" not in caplog.text.split("season change:")[-1]

    def test_earlier_season_games_in_a_window_are_cleaned_up_without_allow_shrink(
        self, warehouse, tmp_path, monkeypatch
    ):
        _played(warehouse, 3)
        _season_line(warehouse, "p26", 2026, "2026-03-01T00:00:00+00:00")
        out = tmp_path / "courtgeek"
        out.mkdir()
        (out / script.FILENAME).write_text(json.dumps(build(warehouse, generated_at="old")))
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        assert [o["game_id"] for o in self._read(out)["players"][f"espn:{ATHLETE}"]["observations"]] == ["g01", "g02", "g03"]

    def test_a_dnp_only_athlete_vanishing_mid_season_is_refused(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        other = self._other(warehouse)
        _played(warehouse, 2)
        _completed_game(warehouse, "o1", 5, home=2)
        _line(warehouse, "o1", 5, athlete_id=other, team_id=2, opponent_team_id=1, dnp=True)
        out = tmp_path / "courtgeek"
        assert self._publish(warehouse.path, out, monkeypatch) == 0
        warehouse.conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'o1'")
        warehouse.conn.commit()
        assert self._publish(warehouse.path, out, monkeypatch) == 1
        assert f"espn:{other}: athlete absent" in caplog.text

    def test_a_historical_dnp_only_entry_in_a_cross_season_artifact_is_refused(
        self, warehouse, tmp_path, monkeypatch, caplog
    ):
        """The unscoped artifact does not say which season a DNP count came
        from, so the guard cannot prove this athlete lost nothing. It refuses
        rather than guess; the season scope must ship before any backfill."""
        other = self._other(warehouse)
        _played(warehouse, 2)
        _season_line(warehouse, "p26", 2026, "2026-03-01T00:00:00+00:00",
                     athlete_id=other, dnp=True)
        out = tmp_path / "courtgeek"
        out.mkdir()
        old = build(warehouse, generated_at="old")
        (out / script.FILENAME).write_text(json.dumps(old))
        assert self._publish(warehouse.path, out, monkeypatch) == 1
        assert f"espn:{other}: athlete absent" in caplog.text
        assert json.loads((out / script.FILENAME).read_text()) == old
