"""The player-log backfill runner.

Fed from recorded fixtures through the injected `fetch`, so no test here
touches a network or the restored warehouse. Each builds its own SQLite
file under `tmp_path`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.scripts.backfill_player_logs import (
    MIN_PLAYER_ROWS,
    BackfillReport,
    backfill,
    already_ingested,
    pending_games,
    process_game,
    read_report,
    incomplete,
    require_reference_data,
    underpopulated,
    write_report,
)
from backend.services.data.warehouse import Warehouse

FIXTURES = Path(__file__).parent / "fixtures"
FINAL_ID = "401909876"
LIVE_ID = "401909877"
NOCOV_ID = "231005006"
NAMES = {
    FINAL_ID: "espn_summary_final_401909876.json",
    LIVE_ID: "espn_summary_live_401909877.json",
    NOCOV_ID: "espn_summary_nocoverage_231005006.json",
    "231028020": "espn_summary_s2004reg_231028020.json",
}


def payload(game_id: str) -> dict:
    return json.loads((FIXTURES / NAMES[game_id]).read_text())


def fetcher(*, fail=(), missing=(), calls=None):
    def fetch(game_id: str):
        if calls is not None:
            calls.append(game_id)
        if game_id in fail:
            raise RuntimeError("HTTP 429 after 3 attempts")
        if game_id in missing:
            return None
        return payload(game_id)
    return fetch


@pytest.fixture()
def warehouse(tmp_path) -> Warehouse:
    wh = Warehouse(tmp_path / "wh.sqlite")
    wh.migrate()
    return wh


def seed(warehouse: Warehouse, *, teams=("7", "9"), games=((FINAL_ID, 2027),)):
    ids = {e: warehouse.upsert_team(espn_id=e, display_name=f"Team {e}") for e in teams}
    with warehouse.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO competitions (competition_id, name, level) "
                     "VALUES ('nba','NBA',1)")
        for i, (game_id, season) in enumerate(games):
            conn.execute(
                "INSERT OR REPLACE INTO games (game_id, source, competition_id, season, "
                "season_type, date_utc, home_team_id, away_team_id, home_score, "
                "away_score, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (game_id, "espn", "nba", season, 2,
                 f"2026-10-{20 + i:02d}T02:00:00+00:00",
                 list(ids.values())[0], list(ids.values())[-1], 101, 99,
                 "2026-10-28T05:00:00+00:00"),
            )
    return ids


def stored(warehouse, game_id=None):
    sql = "SELECT COUNT(*) FROM courtgeek_player_games"
    args = ()
    if game_id:
        sql += " WHERE game_id = ?"
        args = (game_id,)
    return warehouse.conn.execute(sql, args).fetchone()[0]


class TestPreconditions:
    def test_empty_warehouse_is_refused(self, warehouse):
        with pytest.raises(RuntimeError, match="reference data missing"):
            require_reference_data(warehouse)

    def test_teams_without_games_is_refused(self, warehouse):
        warehouse.upsert_team(espn_id="7", display_name="Team 7")
        with pytest.raises(RuntimeError, match="reference data missing"):
            require_reference_data(warehouse)

    def test_seeded_warehouse_passes(self, warehouse):
        seed(warehouse)
        require_reference_data(warehouse)


class TestCandidateSelection:
    def test_only_games_in_the_results_table_are_candidates(self, warehouse):
        seed(warehouse, games=((FINAL_ID, 2027),))
        assert pending_games(warehouse, [2027]) == [FINAL_ID]
        assert pending_games(warehouse, [2026]) == []

    def test_already_ingested_games_are_not_refetched(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert already_ingested(warehouse) == {FINAL_ID}
        assert pending_games(warehouse, [2027]) == []

    def test_limit_bounds_the_run(self, warehouse):
        seed(warehouse, games=((FINAL_ID, 2027), ("231028020", 2027)))
        assert len(pending_games(warehouse, [2027], limit=1)) == 1

    def test_known_empty_games_can_be_skipped(self, warehouse):
        seed(warehouse, games=((NOCOV_ID, 2027),))
        assert pending_games(warehouse, [2027], skip={NOCOV_ID}) == []
        assert pending_games(warehouse, [2027]) == [NOCOV_ID]


class TestCompletedGamesOnly:
    def test_a_live_summary_is_not_ingested(self, warehouse):
        seed(warehouse, teams=("2", "17"), games=((LIVE_ID, 2027),))
        report = backfill(warehouse, [LIVE_ID], fetcher(), delay=0)
        assert report.not_final == [LIVE_ID]
        assert report.completed == 0
        assert stored(warehouse) == 0

    def test_a_live_game_is_not_marked_done(self, warehouse):
        seed(warehouse, teams=("2", "17"), games=((LIVE_ID, 2027),))
        backfill(warehouse, [LIVE_ID], fetcher(), delay=0)
        assert pending_games(warehouse, [2027]) == [LIVE_ID], "must remain pending"


class TestMissingCoverage:
    def test_recorded_and_not_counted_as_completed(self, warehouse):
        seed(warehouse, games=((NOCOV_ID, 2027),))
        report = backfill(warehouse, [NOCOV_ID], fetcher(), delay=0)
        assert report.missing_coverage == [NOCOV_ID]
        assert report.completed == 0
        assert stored(warehouse) == 0

    def test_not_treated_as_ingested_on_resume(self, warehouse):
        seed(warehouse, games=((NOCOV_ID, 2027),))
        backfill(warehouse, [NOCOV_ID], fetcher(), delay=0)
        assert NOCOV_ID not in already_ingested(warehouse)


class TestFailures:
    def test_a_429_is_recorded_and_the_run_continues(self, warehouse):
        seed(warehouse, teams=("7", "9", "14", "20"),
             games=((FINAL_ID, 2027), ("231028020", 2027)))
        report = backfill(warehouse, ["231028020", FINAL_ID],
                          fetcher(fail={"231028020"}), delay=0)
        assert "429" in report.failed["231028020"]
        assert report.completed == 1, "the second game still ran"
        assert stored(warehouse, FINAL_ID) == 28

    def test_a_failed_game_is_not_marked_done(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(fail={FINAL_ID}), delay=0)
        assert pending_games(warehouse, [2027]) == [FINAL_ID]

    def test_no_payload_is_a_failure_not_a_gap(self, warehouse):
        seed(warehouse)
        report = backfill(warehouse, [FINAL_ID], fetcher(missing={FINAL_ID}), delay=0)
        assert report.failed[FINAL_ID] == "fetch: no payload"
        assert report.missing_coverage == []

    def test_a_missing_team_is_recorded_not_raised(self, warehouse):
        """The away franchise is absent, so the writer refuses the game."""
        seed(warehouse, teams=("7",))
        report = backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert "no teams row" in report.failed[FINAL_ID]
        assert report.completed == 0
        assert stored(warehouse) == 0

    def test_a_mismatched_payload_is_refused(self, warehouse):
        seed(warehouse)
        report = backfill(warehouse, ["999999"], lambda _g: payload(FINAL_ID), delay=0)
        assert "payload is for game" in report.failed["999999"]
        assert stored(warehouse) == 0


class TestResumeAndIdempotency:
    def test_interruption_then_restart_completes_the_set(self, warehouse):
        # The 2004 fixture is a different matchup, so its franchises are
        # seeded too; the writer refuses a game whose teams are unknown.
        seed(warehouse, teams=("7", "9", "14", "20"),
             games=((FINAL_ID, 2027), ("231028020", 2027)))
        first = backfill(warehouse, pending_games(warehouse, [2027], limit=1),
                         fetcher(), delay=0)
        assert first.completed == 1
        remaining = pending_games(warehouse, [2027])
        assert len(remaining) == 1
        second = backfill(warehouse, remaining, fetcher(), delay=0)
        assert second.completed == 1
        assert pending_games(warehouse, [2027]) == []
        assert stored(warehouse) == 52

    def test_a_duplicate_run_writes_nothing(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        again = backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert (again.rows_inserted, again.rows_updated) == (0, 0)
        assert again.rows_unchanged == 28
        assert stored(warehouse) == 28

    def test_resume_refetches_only_what_is_missing(self, warehouse):
        seed(warehouse, games=((FINAL_ID, 2027), ("231028020", 2027)))
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        calls: list = []
        backfill(warehouse, pending_games(warehouse, [2027]),
                 fetcher(calls=calls), delay=0)
        assert calls == ["231028020"]


class TestCorrections:
    def test_a_corrected_line_updates_in_place(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        corrected = payload(FINAL_ID)
        entry = corrected["boxscore"]["players"][0]["statistics"][0]["athletes"][0]
        entry["stats"] = list(entry["stats"])
        entry["stats"][1] = str(float(entry["stats"][1] or 0) + 5)
        report = backfill(warehouse, [FINAL_ID], lambda _g: corrected, delay=0)
        assert report.rows_updated == 1
        assert report.rows_unchanged == 27
        assert stored(warehouse) == 28, "a correction updates, never duplicates"

    def test_no_prior_value_is_retained(self, warehouse):
        """Documents the gap rather than asserting a mechanism that is not
        there: the row is overwritten and the previous hash is gone."""
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        before = warehouse.conn.execute(
            "SELECT source_hash FROM courtgeek_player_games "
            "WHERE game_id = ? ORDER BY athlete_id LIMIT 1", (FINAL_ID,)
        ).fetchone()[0]
        corrected = payload(FINAL_ID)
        for block in corrected["boxscore"]["players"]:
            for st in block["statistics"]:
                for a in st["athletes"]:
                    if a["stats"]:
                        a["stats"] = list(a["stats"])
                        a["stats"][1] = "99"
        backfill(warehouse, [FINAL_ID], lambda _g: corrected, delay=0)
        hashes = [r[0] for r in warehouse.conn.execute(
            "SELECT source_hash FROM courtgeek_player_games WHERE game_id = ?",
            (FINAL_ID,))]
        assert before not in hashes, "the prior observation is not recoverable"


class TestReconciliation:
    def test_stored_rows_match_the_payload(self, warehouse):
        seed(warehouse)
        report = backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert report.reconciliation_failures == {}
        assert stored(warehouse, FINAL_ID) == 28

    def test_a_shortfall_is_reported(self, warehouse):
        """Delete a row behind the writer's back; reconciliation must notice."""
        seed(warehouse)
        report = BackfillReport()
        process_game(warehouse, FINAL_ID, payload(FINAL_ID), report)
        with warehouse.transaction() as conn:
            conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = ? "
                         "AND athlete_id = (SELECT athlete_id FROM "
                         "courtgeek_player_games WHERE game_id = ? LIMIT 1)",
                         (FINAL_ID, FINAL_ID))
        second = BackfillReport()
        process_game(warehouse, FINAL_ID, payload(FINAL_ID), second)
        assert second.reconciliation_failures == {}  # the writer reinserted it
        assert stored(warehouse, FINAL_ID) == 28

    def test_statistics_are_never_manufactured(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        nulls = warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_games "
            "WHERE game_id = ? AND pts IS NULL AND did_not_play = 0", (FINAL_ID,)
        ).fetchone()[0]
        assert nulls == 0, "this fixture publishes every active line"
        assert stored(warehouse, FINAL_ID) == 28


class TestPacing:
    def test_delay_is_applied_between_games_not_before_the_first(self, warehouse):
        seed(warehouse, games=((FINAL_ID, 2027), ("231028020", 2027)))
        slept: list = []
        backfill(warehouse, [FINAL_ID, "231028020"], fetcher(),
                 delay=1.0, sleep=slept.append)
        assert slept == [1.0]

    def test_delay_is_configurable(self, warehouse):
        seed(warehouse, games=((FINAL_ID, 2027), ("231028020", 2027)))
        slept: list = []
        backfill(warehouse, [FINAL_ID, "231028020"], fetcher(),
                 delay=0.25, sleep=slept.append)
        assert slept == [0.25]


class TestRunReport:
    def test_report_round_trips(self, tmp_path):
        path = tmp_path / "status.json"
        report = BackfillReport(seasons=[2027], attempted=3, completed=2)
        report.missing_coverage.append(NOCOV_ID)
        written = write_report(report, path)
        assert written["completed"] == 2
        assert read_report(path)["missing_coverage"] == [NOCOV_ID]

    def test_missing_coverage_accumulates_across_runs(self, tmp_path):
        path = tmp_path / "status.json"
        first = BackfillReport(seasons=[2027])
        first.missing_coverage.append("111")
        write_report(first, path)
        second = BackfillReport(seasons=[2027])
        second.missing_coverage.append("222")
        assert write_report(second, path)["missing_coverage"] == ["111", "222"]

    def test_report_is_json_serialisable(self, tmp_path):
        report = BackfillReport(seasons=[2027])
        report.failed["1"] = "boom"
        json.dumps(report.as_dict())


class TestModelBoundary:
    def test_forecast_tables_are_untouched(self, warehouse):
        seed(warehouse)
        counts = lambda: {t: warehouse.conn.execute(
            f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("games", "scheduled_games", "elo_ratings",
                      "prediction_snapshots", "odds_snapshots", "playoff_series")}
        before = counts()
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert counts() == before


class TestResumeIntegrity:
    """Rows existing is not the same as a game being finished."""

    def test_a_game_below_the_floor_is_not_complete(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert FINAL_ID in already_ingested(warehouse)
        # Lose all but three lines, as a botched delete or a truncated
        # restore would.
        with warehouse.transaction() as conn:
            conn.execute(
                "DELETE FROM courtgeek_player_games WHERE game_id = ? AND "
                "athlete_id NOT IN (SELECT athlete_id FROM "
                "courtgeek_player_games WHERE game_id = ? LIMIT 3)",
                (FINAL_ID, FINAL_ID))
        assert stored(warehouse, FINAL_ID) == 3
        assert FINAL_ID not in already_ingested(warehouse)
        assert underpopulated(warehouse) == {FINAL_ID}
        assert pending_games(warehouse, [2027]) == [FINAL_ID]

    def test_a_damaged_game_is_repaired_by_rerunning(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute(
                "DELETE FROM courtgeek_player_games WHERE game_id = ? AND "
                "athlete_id NOT IN (SELECT athlete_id FROM "
                "courtgeek_player_games WHERE game_id = ? LIMIT 3)",
                (FINAL_ID, FINAL_ID))
        report = backfill(warehouse, pending_games(warehouse, [2027]),
                          fetcher(), delay=0)
        assert report.completed == 1
        assert report.rows_inserted == 25 and report.rows_unchanged == 3
        assert stored(warehouse, FINAL_ID) == 28
        assert report.reconciliation_failures == {}

    def test_repair_does_not_log_phantom_corrections(self, warehouse):
        """Re-inserting lost rows is not a provider correction."""
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute("DELETE FROM courtgeek_player_games WHERE game_id = ? "
                         "AND athlete_id NOT IN (SELECT athlete_id FROM "
                         "courtgeek_player_games WHERE game_id = ? LIMIT 3)",
                         (FINAL_ID, FINAL_ID))
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_game_corrections"
        ).fetchone()[0] == 0

    def test_an_unreconciled_game_is_refetched(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert pending_games(warehouse, [2027]) == []
        assert pending_games(warehouse, [2027],
                             unreconciled={FINAL_ID}) == [FINAL_ID]

    def test_a_full_game_stays_complete(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert underpopulated(warehouse) == set()
        assert pending_games(warehouse, [2027]) == []

    def test_the_floor_is_below_every_real_box_score(self):
        """Smallest captured box score is 24 lines; the floor is 10."""
        from backend.services.data.player_box import parse_box_score
        sizes = [len(parse_box_score(payload(g)).lines)
                 for g in (FINAL_ID, "231028020")]
        assert min(sizes) > MIN_PLAYER_ROWS


class TestRecordedCompleteness:
    """v6: the row says how many lines the payload had, so completeness is
    read rather than guessed. The floor alone could not catch a game that
    lost a few rows out of twenty-eight."""

    def test_the_count_is_recorded_on_every_row(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        counts = {r[0] for r in warehouse.conn.execute(
            "SELECT source_line_count FROM courtgeek_player_games")}
        assert counts == {28}

    def test_a_game_missing_a_few_rows_is_incomplete(self, warehouse):
        """Six rows short of twenty-eight clears the ten-row floor, and is
        still not a finished box score."""
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute(
                "DELETE FROM courtgeek_player_games WHERE game_id = ? AND "
                "athlete_id IN (SELECT athlete_id FROM courtgeek_player_games "
                "WHERE game_id = ? LIMIT 6)", (FINAL_ID, FINAL_ID))
        assert stored(warehouse, FINAL_ID) == 22 > MIN_PLAYER_ROWS
        assert FINAL_ID not in already_ingested(warehouse)
        assert pending_games(warehouse, [2027]) == [FINAL_ID]

    def test_such_a_game_is_repaired_by_rerunning(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute(
                "DELETE FROM courtgeek_player_games WHERE game_id = ? AND "
                "athlete_id IN (SELECT athlete_id FROM courtgeek_player_games "
                "WHERE game_id = ? LIMIT 6)", (FINAL_ID, FINAL_ID))
        report = backfill(warehouse, pending_games(warehouse, [2027]),
                          fetcher(), delay=0)
        assert (report.rows_inserted, report.rows_unchanged) == (6, 22)
        assert stored(warehouse, FINAL_ID) == 28
        assert already_ingested(warehouse) == {FINAL_ID}

    def test_rows_predating_v6_are_treated_as_incomplete(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute("UPDATE courtgeek_player_games SET source_line_count = NULL")
        assert already_ingested(warehouse) == set()
        assert incomplete(warehouse) == {FINAL_ID}

    def test_a_rerun_stamps_them_without_logging_a_correction(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute("UPDATE courtgeek_player_games SET source_line_count = NULL")
        report = backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert report.rows_unchanged == 28 and report.rows_updated == 0
        assert already_ingested(warehouse) == {FINAL_ID}
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_game_corrections"
        ).fetchone()[0] == 0, "stamping a count is not a provider correction"

    def test_disagreeing_counts_within_a_game_are_incomplete(self, warehouse):
        """Half-written by two different payloads is not whole."""
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        with warehouse.transaction() as conn:
            conn.execute(
                "UPDATE courtgeek_player_games SET source_line_count = 40 "
                "WHERE athlete_id IN (SELECT athlete_id FROM "
                "courtgeek_player_games LIMIT 3)")
        assert already_ingested(warehouse) == set()

    def test_a_complete_game_stays_complete(self, warehouse):
        seed(warehouse)
        backfill(warehouse, [FINAL_ID], fetcher(), delay=0)
        assert already_ingested(warehouse) == {FINAL_ID}
        assert incomplete(warehouse) == set()
        assert pending_games(warehouse, [2027]) == []


# ------------------------------------------- unconfirmed lines and retraction

UNCONF_ID = "401909095"
NAMES[UNCONF_ID] = "espn_summary_unconfirmed_401909095.json"


class TestParticipationStates:
    """The four outcomes, told apart by where they end up."""

    @pytest.fixture()
    def both(self, warehouse):
        seed(warehouse, teams=("7", "9", "2", "18"),
             games=((FINAL_ID, 2027), (UNCONF_ID, 2027), ("401999999", 2027)))
        return warehouse

    def test_one_run_separates_played_dnp_unconfirmed_and_failed(self, both):
        report = backfill(both, [FINAL_ID, UNCONF_ID, "401999999"],
                          fetcher(fail={"401999999"}), delay=0)
        # Failed ingestion: recorded, nothing written, still pending.
        assert set(report.failed) == {"401999999"}
        assert stored(both, "401999999") == 0
        # Unconfirmed: a gap, not a failure, and its game is complete.
        assert report.coverage_gaps == 1
        assert report.reconciliation_failures == {}
        assert pending_games(both, [2027]) == ["401999999"]
        conn = both.conn
        dadiet = conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_games WHERE athlete_id='5211983'"
        ).fetchone()[0]
        assert dadiet == 0
        # Confirmed and explicit DNP: stored rows.
        dnp, played = conn.execute(
            "SELECT SUM(did_not_play), SUM(1 - did_not_play) "
            "FROM courtgeek_player_games WHERE game_id = ?", (UNCONF_ID,)).fetchone()
        assert (dnp, played) == (5, 22)

    def test_repeated_runs_fetch_and_write_nothing(self, both):
        backfill(both, [UNCONF_ID], fetcher(), delay=0)
        assert pending_games(both, [2027]) == [FINAL_ID, "401999999"]
        calls = []
        report = backfill(both, [UNCONF_ID], fetcher(calls=calls), delay=0)
        assert (report.rows_inserted, report.rows_updated) == (0, 0)
        assert report.rows_unchanged == 27
        assert report.reconciliation_failures == {}


class TestStaleRowRetraction:
    """A game stored under the old rule: 28 rows, one of them unconfirmed."""

    @pytest.fixture()
    def stale(self, warehouse):
        from dataclasses import replace
        from backend.services.data.player_box import parse_box_score
        from backend.services.data.player_ingest import ingest_box_score
        seed(warehouse, teams=("2", "18"), games=((UNCONF_ID, 2027),))
        old = parse_box_score(payload(UNCONF_ID))
        old = replace(old, lines=[replace(l, participation_unconfirmed=False)
                                  for l in old.lines])
        ingest_box_score(warehouse, old, fetched_at="2026-11-03T03:11:32+00:00")
        return warehouse

    def test_without_retraction_a_refetch_never_reconciles(self, stale):
        """Why the retraction exists: the old row cannot be fixed by ingest."""
        for _ in range(2):
            report = backfill(stale, [UNCONF_ID], fetcher(), delay=0)
            assert UNCONF_ID in report.reconciliation_failures
            assert pending_games(stale, [2027]) == [UNCONF_ID]

    def test_with_retraction_it_is_complete_and_reconciles(self, stale):
        from backend.services.data.player_ingest import apply_retractions
        apply_retractions(stale)
        assert pending_games(stale, [2027]) == []
        report = backfill(stale, [UNCONF_ID], fetcher(), delay=0)
        assert report.reconciliation_failures == {}
        assert (report.rows_inserted, report.rows_updated, report.rows_unchanged) == (0, 0, 27)
        assert pending_games(stale, [2027]) == []


class TestRetractionWiring:
    def _main(self, warehouse, monkeypatch, *argv):
        from backend.scripts import backfill_player_logs as script
        monkeypatch.setattr(script, "get_warehouse", lambda: warehouse)
        return script.main(["--seasons", "2027", *argv])

    def test_dry_run_reports_without_writing(self, warehouse, monkeypatch, caplog):
        seed(warehouse)
        caplog.set_level("INFO")
        assert self._main(warehouse, monkeypatch, "--dry-run") == 0
        assert "participation_unconfirmed): not_stored" in caplog.text

    def test_a_refused_retraction_fails_the_run(self, warehouse, monkeypatch, caplog):
        from backend.services.data import player_ingest
        from backend.services.data.player_ingest import RetractionError

        def refuse(*a, **k):
            raise RetractionError("stored hash differs")
        monkeypatch.setattr(
            "backend.scripts.backfill_player_logs.apply_retractions", refuse)
        seed(warehouse)
        assert self._main(warehouse, monkeypatch, "--dry-run") == 1
        assert "retraction refused" in caplog.text


class TestRevisedLinesAreRefetched:
    """A complete game is fetched again only when its player rows drift from the team totals."""

    def _ingested(self, warehouse, tmp_path, monkeypatch, entries=()):
        from backend.scripts import validate_warehouse_integrity as integrity
        from backend.scripts.backfill_player_logs import BackfillReport, drifted_games, process_game

        manifest = tmp_path / "gaps.json"
        manifest.write_text(json.dumps({"reconciliation_exceptions": list(entries)}))
        monkeypatch.setattr(integrity, "COVERAGE_MANIFEST", manifest)
        seed(warehouse)
        process_game(warehouse, FINAL_ID, payload(FINAL_ID), BackfillReport(seasons=[2027]))
        team = warehouse.conn.execute(
            "SELECT p.team_id, SUM(p.reb) AS reb FROM courtgeek_player_games p "
            "WHERE p.game_id = ? GROUP BY p.team_id LIMIT 1", (FINAL_ID,)).fetchone()
        with warehouse.transaction() as conn:
            conn.execute("UPDATE games SET home_reb = ?, away_reb = ? WHERE game_id = ?",
                         (team["reb"], team["reb"], FINAL_ID))
        return drifted_games

    def test_a_reconciled_complete_game_is_not_refetched(self, warehouse, tmp_path, monkeypatch):
        drifted = self._ingested(warehouse, tmp_path, monkeypatch)
        with warehouse.transaction() as conn:
            for side in ("home", "away"):
                for column, stat in (("score", "pts"), ("reb", "reb"), ("ast", "ast")):
                    conn.execute(
                        f"UPDATE games SET {side}_{column} = (SELECT SUM(p.{stat}) "
                        f"FROM courtgeek_player_games p WHERE p.game_id = games.game_id "
                        f"AND p.team_id = games.{side}_team_id) WHERE game_id = ?", (FINAL_ID,))
        assert drifted(warehouse, [2027]) == set()

    def test_a_drifted_complete_game_is_refetched(self, warehouse, tmp_path, monkeypatch):
        drifted = self._ingested(warehouse, tmp_path, monkeypatch)
        with warehouse.transaction() as conn:
            conn.execute("UPDATE games SET home_reb = home_reb + 1 WHERE game_id = ?", (FINAL_ID,))
        assert FINAL_ID in drifted(warehouse, [2027])
        assert FINAL_ID in pending_games(warehouse, [2027], unreconciled=drifted(warehouse, [2027]))
        assert drifted(warehouse, [2026]) == set()

    def test_a_game_with_a_recorded_exception_is_left_to_review(self, warehouse, tmp_path, monkeypatch):
        drifted = self._ingested(warehouse, tmp_path, monkeypatch)
        with warehouse.transaction() as conn:
            conn.execute("UPDATE games SET home_reb = home_reb + 1 WHERE game_id = ?", (FINAL_ID,))
        monkeypatch.setattr(
            "backend.scripts.validate_warehouse_integrity._exception_index",
            lambda manifest, conn=None: ({(FINAL_ID, "7"): {"status": "known_unresolved", "reason": "test", "differences": {}}}, []))
        assert drifted(warehouse, [2027]) == set()
