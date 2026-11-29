"""Read-only player integrity checks and team-total reconciliation.

Every test builds a small `tmp_path` warehouse. The audited discrepancies are
rebuilt from the checked-in manifest, so the classifications stay covered
without the release warehouse.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
import yaml

from backend.scripts import validate_warehouse_integrity as validator
from backend.scripts.validate_warehouse_integrity import (
    KNOWN_UNRESOLVED,
    MISMATCHED,
    PROVIDER_INCONSISTENCY,
    REGRESSED,
    RESOLVED,
    STALE,
    TEAM_MINUTES_TOLERANCE,
    UNEXPLAINED,
    open_read_only,
    run_checks,
    run_player_checks,
)
from backend.services.data.warehouse import Warehouse

GAME = "900"
HOME, AWAY = "1", "2"
DATE = "2026-11-01T00:00:00+00:00"
OBSERVED = "2026-11-01T06:00:00+00:00"
ZERO_MINUTE = "900:h0:hash-900-h0"
RETRIEVED = "2026-11-02T12:00:00+00:00"


@pytest.fixture()
def warehouse(tmp_path) -> Warehouse:
    wh = Warehouse(tmp_path / "test.sqlite")
    wh.migrate()
    with wh.transaction() as conn:
        conn.execute("INSERT INTO competitions (competition_id, name) VALUES ('nba', 'NBA')")
    return wh


def team(wh, espn_id, conference="East"):
    team_id = wh.upsert_team(espn_id=espn_id, display_name=f"Team {espn_id}")
    with wh.transaction() as conn:
        conn.execute("UPDATE teams SET conference = ? WHERE team_id = ?", (conference, team_id))
    return team_id


def add_game(wh, game_id=GAME, home=HOME, away=AWAY, *, overtimes=0, scores=(100, 90),
             totals=((40, 20), (40, 20)), conference="East"):
    home_id, away_id = team(wh, home, conference), team(wh, away, conference)
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO games (game_id, source, competition_id, season, season_type, date_utc, "
            "home_team_id, away_team_id, home_score, away_score, overtimes, home_reb, home_ast, "
            "away_reb, away_ast, fetched_at) VALUES (?, 'espn', 'nba', 2027, 2, ?, ?, ?, ?, ?, ?, "
            "?, ?, ?, ?, ?)",
            (game_id, DATE, home_id, away_id, *scores, overtimes,
             *totals[0], *totals[1], OBSERVED),
        )
    return home_id, away_id


def add_row(wh, athlete, team_id, opponent_id, *, game_id=GAME, did_not_play=0, minutes=48.0,
            pts=0.0, reb=0.0, ast=0.0):
    with wh.transaction() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO courtgeek_athletes (provider, athlete_id, display_name, "
            "first_seen_utc, last_seen_utc) VALUES ('espn', ?, ?, ?, ?)",
            (athlete, athlete, DATE, DATE),
        )
        conn.execute(
            "INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, team_id, "
            "opponent_team_id, date_utc, season, season_type, did_not_play, minutes, pts, reb, ast, "
            "source, source_hash, observed_at, fetched_at, source_line_count) VALUES "
            "(?, 'espn', ?, ?, ?, ?, 2027, 2, ?, ?, ?, ?, ?, 'espn:summary', ?, ?, ?, 1)",
            (game_id, athlete, team_id, opponent_id, DATE, did_not_play, minutes, pts, reb, ast,
             f"hash-{game_id}-{athlete}", OBSERVED, OBSERVED),
        )



def clean_game(wh):
    """A reconciling game whose home side includes a genuine zero-minute row."""
    home_id, away_id = add_game(wh)
    add_row(wh, "h1", home_id, away_id, minutes=240.0, pts=100.0, reb=40.0, ast=20.0)
    add_row(wh, "h0", home_id, away_id, minutes=0.0)
    add_row(wh, "a1", away_id, home_id, minutes=240.0, pts=90.0, reb=40.0, ast=20.0)
    return home_id, away_id


def manifest(*exceptions, zero_minute=(ZERO_MINUTE,)):
    return {"reconciliation_exceptions": list(exceptions),
            "verified_zero_minute_appearances": list(zero_minute)}


def evidence(source="espn_summary", retrieved_at=RETRIEVED, detail="test evidence"):
    return {"source": source, "retrieved_at": retrieved_at, "detail": detail}


def exception(differences, *, game_id=GAME, team_espn_id=HOME, opponent_espn_id=AWAY,
              status=KNOWN_UNRESOLVED, **extra):
    entry = {"game_id": game_id, "team_espn_id": team_espn_id,
             "opponent_espn_id": opponent_espn_id, "date": DATE[:10], "status": status,
             "reason": "test_reason", "recorded_at": RETRIEVED, "differences": differences,
             "evidence": [evidence()]}
    if status == RESOLVED:
        entry["resolution"] = {"resolved_at": "2026-11-03T12:00:00+00:00",
                               "evidence": [evidence(retrieved_at="2026-11-03T12:00:00+00:00")]}
    return {**entry, **extra}


def by_name(checks):
    return {check.name: check for check in checks}


def run(wh, doc=None):
    checks, findings = run_player_checks(wh, manifest() if doc is None else doc)
    return by_name(checks), findings


def execute(wh, sql, *params):
    with wh.transaction() as conn:
        conn.execute(sql, params)


class TestCorruptionIsDetected:
    def test_a_clean_game_passes_every_check(self, warehouse):
        clean_game(warehouse)
        checks, findings = run(warehouse)
        assert all(c.passed for c in checks.values()), [c for c in checks.values() if not c.passed]
        assert findings == []

    def test_duplicate_keys(self, warehouse):
        clean_game(warehouse)
        # The primary key prevents this in normal use, so remove it first.
        with warehouse.transaction() as conn:
            conn.execute("CREATE TABLE copy_rows AS SELECT * FROM courtgeek_player_games")
            conn.execute("DROP TABLE courtgeek_player_games")
            conn.execute("ALTER TABLE copy_rows RENAME TO courtgeek_player_games")
            conn.execute("INSERT INTO courtgeek_player_games "
                         "SELECT * FROM courtgeek_player_games WHERE athlete_id = 'a1'")
        assert not run(warehouse)[0]["player_duplicate_keys"].passed

    @pytest.mark.parametrize("column, value, kind", [
        ("game_id", "missing", "game"),
        ("athlete_id", "missing", "athlete"),
        ("team_id", 99999, "team"),
        ("opponent_team_id", 99999, "opponent"),
    ])
    def test_orphans(self, warehouse, column, value, kind):
        clean_game(warehouse)
        warehouse.conn.commit()
        warehouse.conn.execute("PRAGMA foreign_keys = OFF")
        execute(warehouse, f"UPDATE courtgeek_player_games SET {column} = ? "
                           "WHERE athlete_id = 'a1'", value)
        check = run(warehouse)[0]["player_orphans"]
        assert not check.passed
        assert check.offenders[0][2] == kind

    @pytest.mark.parametrize("column", ["minutes", "pts", "reb", "ast"])
    def test_dnp_with_a_statistic(self, warehouse, column):
        home_id, away_id = clean_game(warehouse)
        add_row(warehouse, "h2", home_id, away_id, did_not_play=1, minutes=None)
        execute(warehouse, f"UPDATE courtgeek_player_games SET {column} = 1 "
                           "WHERE athlete_id = 'h2'")
        assert not run(warehouse)[0]["dnp_without_statistics"].passed

    @pytest.mark.parametrize("column", ["minutes", "pts", "reb", "ast"])
    def test_played_row_missing_a_statistic(self, warehouse, column):
        clean_game(warehouse)
        execute(warehouse, f"UPDATE courtgeek_player_games SET {column} = NULL "
                           "WHERE athlete_id = 'a1'")
        assert not run(warehouse)[0]["played_statistics_present"].passed

    @pytest.mark.parametrize("assignment", [
        "team_id = opponent_team_id",
        "opponent_team_id = team_id",
        "opponent_team_id = NULL",
        "date_utc = '2020-01-01T00:00:00+00:00'",
        "season = 2020",
        "season_type = 3",
    ])
    def test_invalid_relationships(self, warehouse, assignment):
        clean_game(warehouse)
        execute(warehouse, f"UPDATE courtgeek_player_games SET {assignment} "
                           "WHERE athlete_id = 'a1'")
        assert not run(warehouse)[0]["player_relationships"].passed

    def test_a_team_outside_the_game(self, warehouse):
        clean_game(warehouse)
        outsider = team(warehouse, "77")
        execute(warehouse, "UPDATE courtgeek_player_games SET team_id = ? "
                           "WHERE athlete_id = 'a1'", outsider)
        assert not run(warehouse)[0]["player_relationships"].passed

    def test_a_game_with_rows_for_one_team(self, warehouse):
        clean_game(warehouse)
        execute(warehouse, "DELETE FROM courtgeek_player_games WHERE athlete_id = 'a1'")
        assert not run(warehouse)[0]["player_rows_for_both_teams"].passed

    @pytest.mark.parametrize("column, check_name", [
        ("pts", "team_points"), ("reb", "team_rebounds_assists"), ("ast", "team_rebounds_assists"),
    ])
    def test_a_changed_box_stat(self, warehouse, column, check_name):
        clean_game(warehouse)
        execute(warehouse, f"UPDATE courtgeek_player_games SET {column} = {column} + 1 "
                           "WHERE athlete_id = 'a1'")
        checks, findings = run(warehouse)
        assert not checks[check_name].passed
        assert findings[0].classification == UNEXPLAINED

    def test_a_zero_minute_appearance_cannot_vanish(self, warehouse):
        clean_game(warehouse)
        execute(warehouse, "DELETE FROM courtgeek_player_games WHERE athlete_id = 'h0'")
        check = run(warehouse)[0]["zero_minute_appearances"]
        assert not check.passed
        assert check.offenders[0][:2] == (GAME, "h0")

    def test_a_zero_minute_appearance_cannot_become_a_dnp_unrecorded(self, warehouse):
        clean_game(warehouse)
        execute(warehouse, "UPDATE courtgeek_player_games SET did_not_play = 1, minutes = NULL, "
                           "pts = NULL, reb = NULL, ast = NULL WHERE athlete_id = 'h0'")
        assert not run(warehouse)[0]["zero_minute_appearances"].passed


class TestTeamMinutes:
    def _game(self, wh, minutes, *, overtimes=0, conference="East"):
        home_id, away_id = add_game(wh, overtimes=overtimes, conference=conference)
        add_row(wh, "h1", home_id, away_id, minutes=float(minutes), pts=100.0, reb=40.0, ast=20.0)
        add_row(wh, "a1", away_id, home_id, minutes=240.0 + 25 * overtimes,
                pts=90.0, reb=40.0, ast=20.0)

    @pytest.mark.parametrize("minutes", [240 - TEAM_MINUTES_TOLERANCE, 240 + TEAM_MINUTES_TOLERANCE])
    def test_rounding_inside_the_tolerance_passes(self, warehouse, minutes):
        self._game(warehouse, minutes)
        assert run(warehouse)[1] == []

    @pytest.mark.parametrize("minutes", [240 - TEAM_MINUTES_TOLERANCE - 1,
                                         240 + TEAM_MINUTES_TOLERANCE + 1])
    def test_outside_the_tolerance_fails(self, warehouse, minutes):
        self._game(warehouse, minutes)
        assert not run(warehouse)[0]["team_minutes"].passed

    def test_overtime_raises_the_expectation(self, warehouse):
        self._game(warehouse, 290, overtimes=2)
        assert run(warehouse)[1] == []

    def test_a_regulation_total_fails_in_an_overtime_game(self, warehouse):
        self._game(warehouse, 240, overtimes=1)
        assert not run(warehouse)[0]["team_minutes"].passed

    def test_non_franchise_games_have_no_minutes_expectation(self, warehouse):
        self._game(warehouse, 50, conference=None)
        assert run(warehouse)[1] == []


class TestExceptions:
    DIFFERENCE = {"reb": {"players": 41, "team": 40}}

    def _mismatch(self, wh, reb=41.0):
        home_id, away_id = add_game(wh)
        add_row(wh, "h1", home_id, away_id, minutes=240.0, pts=100.0, reb=reb, ast=20.0)
        add_row(wh, "a1", away_id, home_id, minutes=240.0, pts=90.0, reb=40.0, ast=20.0)

    def doc(self, *entries):
        return manifest(*entries, zero_minute=("900:h1:hash-900-h1",))

    @pytest.mark.parametrize("status", [KNOWN_UNRESOLVED, PROVIDER_INCONSISTENCY])
    def test_exact_match_keeps_its_recorded_classification(self, warehouse, status):
        self._mismatch(warehouse)
        home_id, away_id = (warehouse.conn.execute(
            "SELECT team_id FROM teams WHERE espn_id = ?", (espn,)).fetchone()[0]
            for espn in (HOME, AWAY))
        add_row(warehouse, "z0", home_id, away_id, minutes=0.0)
        checks, findings = run(warehouse, manifest(exception(self.DIFFERENCE, status=status),
                                                  zero_minute=("900:z0:hash-900-z0",)))
        assert all(c.passed for c in checks.values())
        assert [f.classification for f in findings] == [status]

    def test_without_an_exception_it_is_unexplained(self, warehouse):
        self._mismatch(warehouse)
        checks, findings = run(warehouse, manifest(zero_minute=("900:h1:hash-900-h1",)))
        assert findings[0].classification == UNEXPLAINED
        assert not checks["team_rebounds_assists"].passed

    def test_a_changed_value_is_not_suppressed(self, warehouse):
        self._mismatch(warehouse, reb=42.0)
        checks, findings = run(warehouse, self.doc(exception(self.DIFFERENCE)))
        assert findings[0].classification == MISMATCHED
        assert not checks["team_rebounds_assists"].passed

    def test_an_additional_stat_is_not_suppressed(self, warehouse):
        self._mismatch(warehouse)
        execute(warehouse, "UPDATE courtgeek_player_games SET ast = 19 WHERE athlete_id = 'h1'")
        _, findings = run(warehouse, self.doc(exception(self.DIFFERENCE)))
        assert findings[0].classification == MISMATCHED
        assert set(findings[0].differences) == {"reb", "ast"}

    def test_the_other_team_in_the_game_is_not_suppressed(self, warehouse):
        self._mismatch(warehouse)
        execute(warehouse, "UPDATE courtgeek_player_games SET reb = 41 WHERE athlete_id = 'a1'")
        checks, findings = run(warehouse, self.doc(exception(self.DIFFERENCE)))
        assert {(f.team_espn_id, f.classification) for f in findings} == {
            (HOME, KNOWN_UNRESOLVED), (AWAY, UNEXPLAINED)}
        assert not checks["team_rebounds_assists"].passed

    def test_an_unrelated_game_is_not_suppressed(self, warehouse):
        self._mismatch(warehouse)
        home_id, away_id = add_game(warehouse, "901", "3", "4")
        add_row(warehouse, "x1", home_id, away_id, game_id="901", minutes=240.0, pts=100.0,
                reb=41.0, ast=20.0)
        add_row(warehouse, "x2", away_id, home_id, game_id="901", minutes=240.0, pts=90.0,
                reb=40.0, ast=20.0)
        checks, findings = run(warehouse, self.doc(exception(self.DIFFERENCE)))
        assert {(f.game_id, f.classification) for f in findings} == {
            (GAME, KNOWN_UNRESOLVED), ("901", UNEXPLAINED)}
        assert not checks["team_rebounds_assists"].passed

    @pytest.mark.parametrize("change", [
        {"status": UNEXPLAINED},
        {"status": STALE},
        {"status": RESOLVED},
        {"reason": ""},
        {"recorded_at": "2026-11-02"},
        {"evidence": "test evidence"},
        {"evidence": []},
        {"evidence": [evidence(source="a blog")]},
        {"evidence": [evidence(retrieved_at="2026-10-31T12:00:00+00:00")]},
        {"evidence": [evidence(retrieved_at="2026-11-02T12:00:00")]},
        {"evidence": [evidence(detail=" ")]},
        {"differences": {}},
        {"differences": {"blocks": {"players": 1, "team": 2}}},
        {"differences": {"reb": {"players": 41}}},
        {"differences": {"reb": {"players": "41", "team": 40}}},
        {"differences": {"reb": {"players": 40, "team": 40}}},
        {"resolution": {"resolved_at": RETRIEVED, "evidence": [evidence()]}},
        {"game_id": ""},
        {"date": "2026-10-31"},
        {"opponent_espn_id": "77"},
        {"team_espn_id": "77"},
    ])
    def test_an_invalid_entry_fails_and_suppresses_nothing(self, warehouse, change):
        self._mismatch(warehouse)
        checks, findings = run(warehouse, self.doc({**exception(self.DIFFERENCE), **change}))
        assert not checks["reconciliation_exceptions_valid"].passed
        assert [f.classification for f in findings] == [UNEXPLAINED]

    def test_a_duplicate_entry_fails(self, warehouse):
        self._mismatch(warehouse)
        entry = exception(self.DIFFERENCE)
        doc = manifest(entry, entry, zero_minute=("900:h1",))
        assert not run(warehouse, doc)[0]["reconciliation_exceptions_valid"].passed

    def test_an_entry_for_a_game_not_in_the_warehouse_fails(self, warehouse):
        self._mismatch(warehouse)
        doc = self.doc(exception(self.DIFFERENCE),
                       exception(self.DIFFERENCE, game_id="404"))
        checks, findings = run(warehouse, doc)
        assert not checks["reconciliation_exceptions_valid"].passed
        assert [f.classification for f in findings] == [KNOWN_UNRESOLVED]

    def test_an_entry_for_a_played_game_without_player_rows_fails(self, warehouse):
        self._mismatch(warehouse)
        add_game(warehouse, "902", "3", "4")
        doc = self.doc(exception(self.DIFFERENCE),
                       exception(self.DIFFERENCE, game_id="902", team_espn_id="3",
                                 opponent_espn_id="4"))
        assert not run(warehouse, doc)[0]["reconciliation_exceptions_valid"].passed

    def test_the_opponent_may_be_either_side(self, warehouse):
        self._mismatch(warehouse)
        execute(warehouse, "UPDATE courtgeek_player_games SET reb = 41 WHERE athlete_id = 'a1'")
        doc = self.doc(exception(self.DIFFERENCE),
                       exception(self.DIFFERENCE, team_espn_id=AWAY, opponent_espn_id=HOME))
        checks, findings = run(warehouse, doc)
        assert checks["reconciliation_exceptions_valid"].passed
        assert [f.classification for f in findings] == [KNOWN_UNRESOLVED] * 2


class TestExceptionLifecycle:
    DIFFERENCE = {"reb": {"players": 41, "team": 40}}

    def _game(self, wh, reb):
        home_id, away_id = add_game(wh)
        add_row(wh, "h1", home_id, away_id, minutes=240.0, pts=100.0, reb=float(reb), ast=20.0)
        add_row(wh, "a1", away_id, home_id, minutes=240.0, pts=90.0, reb=40.0, ast=20.0)
        add_row(wh, "z0", home_id, away_id, minutes=0.0)

    def _run(self, wh, entry):
        return run(wh, manifest(entry, zero_minute=("900:z0:hash-900-z0",)))

    @pytest.mark.parametrize("status", [KNOWN_UNRESOLVED, PROVIDER_INCONSISTENCY])
    def test_a_fixed_open_exception_is_stale_and_fails(self, warehouse, status):
        self._game(warehouse, 40)
        checks, findings = self._run(warehouse, exception(self.DIFFERENCE, status=status))
        assert [f.classification for f in findings] == [STALE]
        assert findings[0].differences == {"reb": {"players": 41.0, "team": 40.0}}
        assert not checks["reconciliation_exceptions_current"].passed
        assert checks["team_rebounds_assists"].passed

    def test_a_recorded_resolution_is_resolved_and_passes(self, warehouse):
        self._game(warehouse, 40)
        checks, findings = self._run(warehouse, exception(self.DIFFERENCE, status=RESOLVED))
        assert [f.classification for f in findings] == [RESOLVED]
        assert all(c.passed for c in checks.values())

    @pytest.mark.parametrize("reb", [41, 43])
    def test_a_resolved_exception_that_differs_again_regressed(self, warehouse, reb):
        self._game(warehouse, reb)
        checks, findings = self._run(warehouse, exception(self.DIFFERENCE, status=RESOLVED))
        assert [f.classification for f in findings] == [REGRESSED]
        assert not checks["team_rebounds_assists"].passed

    def test_a_moved_value_is_mismatched_and_fails(self, warehouse):
        self._game(warehouse, 39)
        checks, findings = self._run(warehouse, exception(self.DIFFERENCE))
        assert [f.classification for f in findings] == [MISMATCHED]
        assert not checks["team_rebounds_assists"].passed
        assert checks["reconciliation_exceptions_current"].passed

    def test_the_full_lifecycle(self, warehouse):
        self._game(warehouse, 41)
        entry = exception(self.DIFFERENCE)
        assert [f.classification for f in self._run(warehouse, entry)[1]] == [KNOWN_UNRESOLVED]
        execute(warehouse, "UPDATE courtgeek_player_games SET reb = 40 WHERE athlete_id = 'h1'")
        assert [f.classification for f in self._run(warehouse, entry)[1]] == [STALE]
        resolved = exception(self.DIFFERENCE, status=RESOLVED)
        assert resolved["differences"] == entry["differences"]
        assert [f.classification for f in self._run(warehouse, resolved)[1]] == [RESOLVED]
        execute(warehouse, "UPDATE courtgeek_player_games SET reb = 41 WHERE athlete_id = 'h1'")
        assert [f.classification for f in self._run(warehouse, resolved)[1]] == [REGRESSED]

    @pytest.mark.parametrize("resolution", [
        None,
        {"resolved_at": "not a time", "evidence": [evidence()]},
        {"resolved_at": RETRIEVED, "evidence": []},
        {"resolved_at": RETRIEVED, "evidence": [evidence(source="memory")]},
    ])
    def test_a_resolution_needs_a_time_and_evidence(self, warehouse, resolution):
        self._game(warehouse, 40)
        entry = exception(self.DIFFERENCE, status=RESOLVED)
        if resolution is None:
            del entry["resolution"]
        else:
            entry["resolution"] = resolution
        checks, findings = self._run(warehouse, entry)
        assert not checks["reconciliation_exceptions_valid"].passed
        assert findings == []


class TestZeroValuesStayValid:
    def test_zero_statistics_are_valid(self, warehouse):
        home_id, away_id = clean_game(warehouse)
        add_row(warehouse, "h2", home_id, away_id, minutes=0.0, pts=0.0, reb=0.0, ast=0.0)
        checks, findings = run(warehouse)
        assert all(c.passed for c in checks.values())
        assert findings == []

    def test_zero_minutes_with_a_statistic_stays_valid(self, warehouse):
        home_id, away_id = add_game(warehouse)
        add_row(warehouse, "h0", home_id, away_id, minutes=0.0, reb=1.0)
        add_row(warehouse, "h1", home_id, away_id, minutes=240.0, pts=100.0, reb=39.0, ast=20.0)
        add_row(warehouse, "a1", away_id, home_id, minutes=240.0, pts=90.0, reb=40.0, ast=20.0)
        checks, _ = run(warehouse)
        assert all(c.passed for c in checks.values())

    def test_an_archived_correction_is_reported_and_fails_until_reviewed(self, warehouse):
        clean_game(warehouse)
        with warehouse.transaction() as conn:
            conn.execute(
                "INSERT INTO courtgeek_player_game_corrections (game_id, provider, athlete_id, "
                "revision, team_id, date_utc, season, season_type, did_not_play, source, "
                "source_hash, observed_at, fetched_at, superseded_by_hash, hash_version, "
                "detected_at) SELECT game_id, provider, athlete_id, 1, team_id, date_utc, season, "
                "season_type, did_not_play, source, source_hash, observed_at, fetched_at, 'new', "
                "2, observed_at FROM courtgeek_player_games WHERE athlete_id = 'h0'"
            )
            conn.execute("UPDATE courtgeek_player_games SET minutes = 3, source_hash = 'new' "
                         "WHERE athlete_id = 'h0'")
        check = run(warehouse)[0]["zero_minute_appearances"]
        assert not check.passed
        assert "1 changed by an archived correction, 0 lost" in check.detail

    def test_a_changed_hash_without_an_archive_is_lost(self, warehouse):
        clean_game(warehouse)
        execute(warehouse, "UPDATE courtgeek_player_games SET source_hash = 'other' "
                           "WHERE athlete_id = 'h0'")
        check = run(warehouse)[0]["zero_minute_appearances"]
        assert not check.passed
        assert "0 changed by an archived correction, 1 lost" in check.detail

    def test_an_unrelated_archive_does_not_explain_a_change(self, warehouse):
        clean_game(warehouse)
        with warehouse.transaction() as conn:
            conn.execute(
                "INSERT INTO courtgeek_player_game_corrections (game_id, provider, athlete_id, "
                "revision, team_id, date_utc, season, season_type, did_not_play, source, "
                "source_hash, observed_at, fetched_at, superseded_by_hash, hash_version, "
                "detected_at) SELECT game_id, provider, athlete_id, 1, team_id, date_utc, season, "
                "season_type, did_not_play, source, 'some-other-hash', observed_at, fetched_at, "
                "'new', 2, observed_at FROM courtgeek_player_games WHERE athlete_id = 'h0'"
            )
            conn.execute("UPDATE courtgeek_player_games SET source_hash = 'new' "
                         "WHERE athlete_id = 'h0'")
        assert "1 lost" in run(warehouse)[0]["zero_minute_appearances"].detail

    @pytest.mark.parametrize("item", ["900:h0", "900:h0:", 900])
    def test_a_malformed_baseline_item_fails(self, warehouse, item):
        clean_game(warehouse)
        assert not run(warehouse, manifest(zero_minute=(ZERO_MINUTE, item)))[0][
            "zero_minute_appearances"].passed

    def test_a_missing_baseline_fails(self, warehouse):
        clean_game(warehouse)
        doc = manifest(zero_minute=())
        assert not run(warehouse, doc)[0]["zero_minute_appearances"].passed

    def test_a_repeated_baseline_key_fails(self, warehouse):
        clean_game(warehouse)
        doc = manifest(zero_minute=(ZERO_MINUTE, ZERO_MINUTE))
        assert not run(warehouse, doc)[0]["zero_minute_appearances"].passed


class TestAuditedManifest:
    """The checked-in manifest records the audited discrepancies exactly."""

    @pytest.fixture()
    def entries(self):
        return validator.load_coverage_manifest()["reconciliation_exceptions"]

    def test_the_audit_counts(self, entries):
        reasons = [entry["reason"] for entry in entries]
        assert len(entries) == 22
        assert reasons.count("d2_pending_correction") == 3
        assert reasons.count("olbrich_unattributed_line") == 17
        assert reasons.count("espn_team_totals_inconsistent") == 2

    def test_statuses_and_scope(self, entries):
        for entry in entries:
            if entry["reason"] == "espn_team_totals_inconsistent":
                assert entry["status"] == PROVIDER_INCONSISTENCY
                assert entry["game_id"] == "401704652"
            else:
                assert entry["status"] == KNOWN_UNRESOLVED
            if entry["reason"] == "olbrich_unattributed_line":
                assert entry["team_espn_id"] == "4"

    def test_every_entry_is_valid_and_unique(self, entries):
        index, problems = validator._exception_index({"reconciliation_exceptions": entries})
        assert problems == []
        assert len(index) == 22

    def test_235_unique_zero_minute_appearances(self):
        """227 from WP-D.4B.4, plus the 8 reviewed on 2026-11-29.

        The count is pinned so the list cannot grow without a review. Each of the eight added is
        named in its game's ESPN play-by-play entering the game, and its hash is the one the
        project's own `player_box.parse_box_score` derives from the published box score.
        """
        verified = validator.load_coverage_manifest()["verified_zero_minute_appearances"]
        assert len(verified) == len({item.rsplit(":", 1)[0] for item in verified}) == 235
        assert all(len(item.split(":")[2]) == 64 for item in verified)

    def test_evidence_is_dated_and_sourced_by_reason(self, entries):
        expected = {
            "d2_pending_correction": ["espn_summary", "espn_summary"],
            "olbrich_unattributed_line": ["espn_summary", "espn_gamelog", "espn_play_by_play"],
            "espn_team_totals_inconsistent": ["espn_summary", "espn_play_by_play"],
        }
        for entry in entries:
            assert [item["source"] for item in entry["evidence"]] == expected[entry["reason"]]
            assert entry["date"] < min(item["retrieved_at"] for item in entry["evidence"])
            assert "resolution" not in entry

    def test_olbrich_evidence_equals_the_recorded_shortfall(self, entries):
        for entry in entries:
            if entry["reason"] != "olbrich_unattributed_line":
                continue
            detail = entry["evidence"][1]["detail"]
            for stat in ("pts", "reb", "ast"):
                pair = entry["differences"].get(stat, {"players": 0, "team": 0})
                assert f"{pair['team'] - pair['players']} {stat}" in detail

    @staticmethod
    def _rebuild(wh, entry, *, corrected=False):
        """A game whose stored totals produce exactly this entry's numbers."""
        differences = entry["differences"]

        def value(stat, default):
            pair = differences.get(stat)
            if pair is None:
                return default, default
            return (pair["team"] if corrected else pair["players"]), pair["team"]

        pts, team_pts = value("pts", 100)
        reb, team_reb = value("reb", 40)
        ast, team_ast = value("ast", 20)
        minutes, _ = value("minutes", 240)
        home_id, away_id = add_game(wh, entry["game_id"], entry["team_espn_id"],
                                    entry["opponent_espn_id"], scores=(team_pts, 90),
                                    totals=((team_reb, team_ast), (40, 20)))
        execute(wh, "UPDATE games SET date_utc = ? WHERE game_id = ?",
                f"{entry['date']}T00:00:00+00:00", entry["game_id"])
        add_row(wh, "subject", home_id, away_id, game_id=entry["game_id"], minutes=float(minutes),
                pts=float(pts), reb=float(reb), ast=float(ast))
        add_row(wh, "other", away_id, home_id, game_id=entry["game_id"], minutes=240.0,
                pts=90.0, reb=40.0, ast=20.0)
        return manifest(entry, zero_minute=(f"{entry['game_id']}:subject:hash-{entry['game_id']}-subject",))

    def test_each_audited_discrepancy_is_classified(self, tmp_path, entries):
        for position, entry in enumerate(entries):
            wh = Warehouse(tmp_path / f"{position}.sqlite")
            wh.migrate()
            with wh.transaction() as conn:
                conn.execute("INSERT INTO competitions (competition_id, name) VALUES ('nba', 'NBA')")
            checks, findings = run_player_checks(wh, self._rebuild(wh, entry))
            assert [f.classification for f in findings] == [entry["status"]], entry
            names = by_name(checks)
            assert names["team_points"].passed
            assert names["team_rebounds_assists"].passed
            assert names["team_minutes"].passed

    def test_a_published_d2_correction_is_stale_until_recorded(self, warehouse, entries):
        entry = next(e for e in entries if e["reason"] == "d2_pending_correction")
        doc = self._rebuild(warehouse, entry, corrected=True)
        checks, findings = run_player_checks(warehouse, doc)
        assert [f.classification for f in findings] == [STALE]
        assert not by_name(checks)["reconciliation_exceptions_current"].passed


class TestReadOnly:
    @staticmethod
    def _digest(conn):
        rows = []
        for table in ("courtgeek_player_games", "courtgeek_athletes",
                      "courtgeek_player_game_corrections", "games", "teams"):
            rows.append(sorted(map(repr, map(tuple, conn.execute(f"SELECT * FROM {table}")))))
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

    @pytest.fixture()
    def closed_file(self, warehouse, tmp_path):
        clean_game(warehouse)
        warehouse.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        warehouse.conn.execute("PRAGMA journal_mode = DELETE")
        warehouse.conn.close()
        return tmp_path / "test.sqlite"

    def test_validation_changes_no_observation(self, warehouse):
        clean_game(warehouse)
        before = self._digest(warehouse.conn)
        changes = warehouse.conn.total_changes
        run_player_checks(warehouse, manifest())
        assert self._digest(warehouse.conn) == before
        assert warehouse.conn.total_changes == changes

    def test_read_only_runs_leave_the_file_byte_identical(self, closed_file, capsys, monkeypatch):
        monkeypatch.setattr(validator, "load_coverage_manifest", lambda: manifest())
        before = hashlib.sha256(closed_file.read_bytes()).hexdigest()
        validator.main(["--player-checks", "--read-only", str(closed_file)])
        assert hashlib.sha256(closed_file.read_bytes()).hexdigest() == before
        assert not closed_file.with_name("test.sqlite-wal").exists()
        output = capsys.readouterr().out
        assert "reconciliation: unexplained 0, mismatched 0, regressed 0, stale 0" in output

    def test_the_read_only_connection_refuses_writes(self, closed_file):
        wh = open_read_only(closed_file)
        with pytest.raises(sqlite3.OperationalError):
            wh.conn.execute("DELETE FROM courtgeek_player_games")

    def test_unexplained_discrepancy_exits_non_zero(self, closed_file, monkeypatch):
        conn = sqlite3.connect(closed_file)
        conn.execute("UPDATE courtgeek_player_games SET pts = 1 WHERE athlete_id = 'a1'")
        conn.commit()
        conn.close()
        monkeypatch.setattr(validator, "load_coverage_manifest", lambda: manifest())
        assert validator.main(["--player-checks", "--read-only", str(closed_file), "--quiet"]) == 1

    def test_read_only_refuses_fix_placeholders(self, closed_file):
        with pytest.raises(SystemExit):
            validator.main(["--read-only", str(closed_file), "--fix-placeholders"])

    def test_a_missing_path_is_an_error_not_a_new_database(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            open_read_only(tmp_path / "absent.sqlite")
        assert not (tmp_path / "absent.sqlite").exists()


class TestDefaultBehaviorIsUnchanged:
    def test_run_checks_has_no_player_checks(self, warehouse):
        clean_game(warehouse)
        names = {check.name for check in run_checks(warehouse)}
        assert not names & {"team_points", "zero_minute_appearances", "player_orphans"}

    def test_the_daily_workflow_does_not_enable_them(self):
        workflow = yaml.safe_load(
            (validator.COVERAGE_MANIFEST.parents[3] / ".github/workflows/daily_forecast.yml").read_text()
        )
        commands = [step.get("run", "") for step in workflow["jobs"]["forecast"]["steps"]]
        invocations = [c for c in commands if "validate_warehouse_integrity" in c]
        assert invocations and not any("--player-checks" in c for c in invocations)


class TestVersionedZeroMinuteBaseline:
    """The baseline that applies is the one the warehouse under test was verified against.

    The baseline is global: every item has to be found in whatever warehouse is
    checked. A frozen warehouse cannot hold a row from a game played after it
    was frozen, so once the current list grew past it the frozen file failed its
    own check -- not because a row was lost, but because it was being asked for
    rows that never existed in it. `verified_zero_minute_revisions` pins each
    earlier set to that immutable file's SHA-256, which is the same hash
    `research_warehouse_topup.VERIFIED_RESEARCH_WAREHOUSE` and every 8C model
    artifact already declare. The file itself is never touched.
    """

    LATER = "901:late:" + "f" * 64

    def pinned(self, wh, zero_minute=(ZERO_MINUTE,), later=(LATER,)):
        doc = manifest(zero_minute=zero_minute)
        doc["verified_zero_minute_revisions"] = [
            {"revision": 1,
             "frozen_warehouse_sha256": [validator.warehouse_sha256(wh)],
             "verified_after_this_revision": list(later)}]
        return doc

    def test_the_hash_is_the_files_own_and_is_not_invented(self, warehouse):
        clean_game(warehouse)
        digest = hashlib.sha256(warehouse.path.read_bytes()).hexdigest()
        assert validator.warehouse_sha256(warehouse) == digest

    def test_a_warehouse_with_no_file_falls_back_to_the_current_revision(self, tmp_path):
        missing = Warehouse(tmp_path / "nowhere" / "absent.sqlite")
        assert validator.warehouse_sha256(missing) is None
        doc = {"verified_zero_minute_appearances": [ZERO_MINUTE, self.LATER],
               "verified_zero_minute_revisions": [
                   {"revision": 1, "frozen_warehouse_sha256": ["0" * 64],
                    "verified_after_this_revision": [self.LATER]}]}
        items, revision, malformed = validator.zero_minute_baseline(doc, None)
        assert items == [ZERO_MINUTE, self.LATER] and revision is None and malformed == []

    def test_an_unpinned_hash_gets_the_whole_current_list(self):
        doc = {"verified_zero_minute_appearances": [ZERO_MINUTE, self.LATER],
               "verified_zero_minute_revisions": [
                   {"revision": 1, "frozen_warehouse_sha256": ["0" * 64],
                    "verified_after_this_revision": [self.LATER]}]}
        items, revision, _ = validator.zero_minute_baseline(doc, "1" * 64)
        assert items == [ZERO_MINUTE, self.LATER] and revision is None

    def test_a_pinned_hash_gets_the_set_that_revision_was_verified_with(self):
        doc = {"verified_zero_minute_appearances": [ZERO_MINUTE, self.LATER],
               "verified_zero_minute_revisions": [
                   {"revision": 1, "frozen_warehouse_sha256": ["0" * 64],
                    "verified_after_this_revision": [self.LATER]}]}
        items, revision, malformed = validator.zero_minute_baseline(doc, "0" * 64)
        assert items == [ZERO_MINUTE] and revision["revision"] == 1 and malformed == []

    def test_a_later_item_missing_from_the_current_list_is_malformed(self, warehouse):
        """A revision that drifted from the list it subtracts from is a defect, not a filter."""
        clean_game(warehouse)
        doc = self.pinned(warehouse, zero_minute=(ZERO_MINUTE,), later=(self.LATER,))
        _, _, malformed = validator.zero_minute_baseline(doc, validator.warehouse_sha256(warehouse))
        assert malformed and self.LATER in malformed[0]
        assert not run(warehouse, doc)[0]["zero_minute_appearances"].passed

    def test_the_pin_asks_for_exactly_its_own_set(self, warehouse):
        """The pin is stricter, not looser: a pinned file must hold its whole revision.

        Unpinned, an item for a game the warehouse does not hold is out of scope
        and reported -- a warehouse that has dropped a whole game is caught by
        `run_checks` (`season_shape`), not by this baseline. Pinned, the same
        item is a failure, because the hash asserts which file this is and
        therefore exactly which set it holds.
        """
        clean_game(warehouse)
        wider = self.pinned(warehouse, zero_minute=(ZERO_MINUTE, self.LATER), later=())
        pinned_check = run(warehouse, wider)[0]["zero_minute_appearances"]
        assert not pinned_check.passed and "1 out of scope" in pinned_check.detail

        doc = self.pinned(warehouse, zero_minute=(ZERO_MINUTE, self.LATER))
        check = run(warehouse, doc)[0]["zero_minute_appearances"]
        assert check.passed
        assert "1 of 1 verified zero-minute appearances unchanged (revision 1)" in check.detail

    def test_a_game_the_warehouse_does_not_hold_is_out_of_scope_not_lost(self, warehouse):
        clean_game(warehouse)
        check = run(warehouse, manifest(zero_minute=(ZERO_MINUTE, self.LATER)))[0][
            "zero_minute_appearances"]
        assert "0 lost, 1 out of scope" in check.detail

    def test_a_row_lost_from_a_game_the_warehouse_holds_still_fails(self, warehouse):
        """The scope is the game, so nothing inside a stored game escapes the check."""
        clean_game(warehouse)
        execute(warehouse, "DELETE FROM courtgeek_player_games WHERE athlete_id = 'h0'")
        for doc in (manifest(), self.pinned(warehouse, later=())):
            check = run(warehouse, doc)[0]["zero_minute_appearances"]
            assert not check.passed and "1 lost, 0 out of scope" in check.detail

    def test_the_checked_in_revision_is_the_227_the_frozen_base_was_verified_with(self):
        doc = validator.load_coverage_manifest()
        frozen = "8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa"
        assert doc["verified_zero_minute_revisions"][0]["frozen_warehouse_sha256"] == [frozen]
        items, revision, malformed = validator.zero_minute_baseline(doc, frozen)
        assert malformed == [] and revision["revision"] == 1 and len(items) == 227
        assert set(items) < set(doc["verified_zero_minute_appearances"])
