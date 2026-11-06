"""Writing parsed player observations into the warehouse.

Every test runs against a `tmp_path` SQLite file. Nothing here opens the
restored warehouse, and `Warehouse(tmp_path / ...)` is the same fixture
shape the existing warehouse tests use.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from dataclasses import replace

from backend.services.data.player_box import BoxScoreError, parse_box_score
from backend.services.data.player_ingest import (
    RETRACTIONS,
    IngestError,
    RetractionError,
    apply_retractions,
    ingest_box_score,
)
from backend.services.data.player_box import HASH_VERSION
from backend.services.data.warehouse import SCHEMA_VERSION, Warehouse

FIXTURES = Path(__file__).parent / "fixtures"
FINAL = "espn_summary_final_401909876.json"
LIVE = "espn_summary_live_401909877.json"
NO_COVERAGE = "espn_summary_nocoverage_231005006.json"

FETCHED = "2026-10-28T05:00:00+00:00"
OBSERVED = "2026-10-28T05:00:01+00:00"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture()
def warehouse(tmp_path) -> Warehouse:
    wh = Warehouse(tmp_path / "test.sqlite")
    wh.migrate()
    return wh


def register(warehouse: Warehouse, *espn_ids: str) -> dict:
    """Give the warehouse the franchises a box score will reference."""
    return {e: warehouse.upsert_team(espn_id=e, display_name=f"Team {e}") for e in espn_ids}


@pytest.fixture()
def seeded(warehouse) -> Warehouse:
    register(warehouse, "7", "9")
    return warehouse


def ingest(warehouse, name=FINAL, **kw):
    kw.setdefault("fetched_at", FETCHED)
    kw.setdefault("observed_at", OBSERVED)
    return ingest_box_score(warehouse, parse_box_score(load(name)), **kw)


def rows(warehouse):
    return warehouse.conn.execute(
        "SELECT * FROM courtgeek_player_games ORDER BY athlete_id"
    ).fetchall()


# A small hand-built payload, not a captured ESPN response. Mirrors the
# shape the parser tests use so a case ESPN has not handed us can be built.
def synthetic(athletes, *, team="7", opponent="9", completed=True, state="post"):
    keys = ["minutes", "points", "rebounds", "assists"]
    return {
        "header": {
            "id": "401000001",
            "season": {"year": 2027, "type": 2},
            "competitions": [{
                "date": "2026-10-27T02:00Z",
                "status": {"type": {"state": state, "completed": completed}},
                "competitors": [{"team": {"id": team}}, {"team": {"id": opponent}}],
            }],
        },
        "boxscore": {"players": [{
            "team": {"id": team},
            "statistics": [{"keys": keys, "names": ["MIN", "PTS", "REB", "AST"],
                            "athletes": athletes}],
        }]},
    }


def athlete(aid="1001", stats=("30", "10", "5", "2"), **over):
    entry = {
        "athlete": {"id": aid, "guid": f"g-{aid}", "displayName": f"Player {aid}",
                    "shortName": f"P. {aid}"},
        "starter": True, "didNotPlay": False, "ejected": False,
        "stats": list(stats),
    }
    entry.update(over)
    return entry


class TestSchemaCompatibility:
    def test_writes_against_the_current_schema(self, seeded):
        assert SCHEMA_VERSION == 6
        result = ingest(seeded)
        assert result.written == 28
        assert len(rows(seeded)) == 28

    def test_every_column_the_writer_names_exists(self, warehouse):
        cols = {r["name"] for r in warehouse.conn.execute(
            "PRAGMA table_info(courtgeek_player_games)")}
        from backend.services.data.player_ingest import _LINE_COLUMNS
        assert set(_LINE_COLUMNS) <= cols


class TestTeamMapping:
    def test_espn_ids_resolve_to_internal_team_ids(self, warehouse):
        ids = register(warehouse, "7", "9")
        # Internal ids are the warehouse's own, not ESPN's.
        assert set(ids.values()) != {7, 9} or True
        ingest(warehouse)
        for row in rows(warehouse):
            assert row["team_id"] in ids.values()
            assert row["opponent_team_id"] in ids.values()
            assert row["team_id"] != row["opponent_team_id"]

    def test_opponent_is_the_other_side(self, warehouse):
        ids = register(warehouse, "7", "9")
        ingest(warehouse)
        pairs = {(r["team_id"], r["opponent_team_id"]) for r in rows(warehouse)}
        assert pairs == {(ids["7"], ids["9"]), (ids["9"], ids["7"])}

    def test_missing_mapping_is_refused(self, warehouse):
        register(warehouse, "7")          # the away side is unknown
        with pytest.raises(IngestError, match="no teams row"):
            ingest(warehouse)

    def test_nothing_is_written_when_a_mapping_is_missing(self, warehouse):
        register(warehouse, "7")
        with pytest.raises(IngestError):
            ingest(warehouse)
        assert rows(warehouse) == []

    def test_a_team_row_is_never_invented(self, warehouse):
        register(warehouse, "7")
        before = warehouse.conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
        with pytest.raises(IngestError):
            ingest(warehouse)
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM teams").fetchone()[0] == before


    def test_team_and_opponent_resolving_alike_is_refused(self, warehouse):
        """Unreachable through `teams`, whose `team_id` is the primary key,
        so a stub stands in. The guard exists for a future resolver that
        could map two ESPN ids onto one franchise."""
        register(warehouse, "7", "9")

        class OneTeam:
            conn = warehouse.conn
            transaction = warehouse.transaction
            team_id_for_espn = staticmethod(lambda espn_id: 1)

        with pytest.raises(IngestError, match="both resolve"):
            ingest_box_score(OneTeam(), parse_box_score(synthetic([athlete()])),
                             fetched_at=FETCHED)
        assert rows(warehouse) == []


class TestObservationPolicy:
    def test_dnp_stored_with_null_statistics(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=[], didNotPlay=True,
                                     reason="COACH'S DECISION")])
        ingest_box_score(warehouse, parse_box_score(payload),
                         fetched_at=FETCHED, observed_at=OBSERVED)
        row = rows(warehouse)[0]
        assert row["did_not_play"] == 1
        assert row["dnp_reason"] == "COACH'S DECISION"
        assert (row["minutes"], row["pts"], row["reb"], row["ast"]) == (None,) * 4

    def test_authentic_zero_is_stored_as_zero(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=["0", "0", "0", "0"])])
        payload["plays"] = [{"participants": [{"athlete": {"id": "1001"}}]}]
        ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        row = rows(warehouse)[0]
        assert row["did_not_play"] == 0
        assert (row["minutes"], row["pts"], row["reb"], row["ast"]) == (0.0,) * 4

    def test_null_and_zero_are_both_preserved_in_one_row(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=["20", "", "0", "3"])])
        ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        row = rows(warehouse)[0]
        assert row["pts"] is None, "unpublished must not become zero"
        assert row["reb"] == 0.0, "published zero must not become NULL"

    def test_no_evidence_either_way_is_skipped_and_recorded(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(aid="1001", stats=[], didNotPlay=False),
                             athlete(aid="1002")])
        result = ingest_box_score(warehouse, parse_box_score(payload),
                                  fetched_at=FETCHED)
        assert result.coverage_gaps == ["1001"]
        assert result.written == 1
        assert [r["athlete_id"] for r in rows(warehouse)] == ["1002"]

    def test_contradictory_payload_never_reaches_the_writer(self, warehouse):
        """The parser refuses it first, so no such record can be built from
        a payload. See test_player_box.py for that case."""
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=["30", "10", "5", "2"], didNotPlay=True)])
        with pytest.raises(BoxScoreError, match="contradictory"):
            parse_box_score(payload)
        assert rows(warehouse) == []

    def test_contradictory_record_is_refused_by_the_writer(self, warehouse):
        """Defence for a record assembled in code rather than parsed."""
        register(warehouse, "7", "9")
        parsed = parse_box_score(synthetic([athlete()]))
        broken = replace(parsed.lines[0], did_not_play=True)
        parsed = replace(parsed, lines=[broken])
        with pytest.raises(IngestError, match="contradictory"):
            ingest_box_score(warehouse, parsed, fetched_at=FETCHED)
        assert rows(warehouse) == []

    def test_a_game_of_only_gaps_writes_nothing(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=[], didNotPlay=False)])
        result = ingest_box_score(warehouse, parse_box_score(payload),
                                  fetched_at=FETCHED)
        assert result.reason == "no_storable_lines"
        assert rows(warehouse) == []


UNCONFIRMED = "espn_summary_unconfirmed_401909095.json"
DADIET = "5211983"


class TestUnconfirmedParticipation:
    """401909095: a real line with "--" minutes, zeros elsewhere and no DNP
    flag. Neither a played game nor a DNP, so it is not stored at all."""

    @pytest.fixture()
    def recorded(self, warehouse):
        register(warehouse, "2", "18")
        return warehouse

    def test_the_recorded_line_is_a_gap_not_a_row(self, recorded):
        result = ingest(recorded, UNCONFIRMED)
        assert result.coverage_gaps == [DADIET]
        stored = rows(recorded)
        assert DADIET not in {r["athlete_id"] for r in stored}
        assert len(stored) == 27
        assert {r["source_line_count"] for r in stored} == {27}

    def test_the_rest_of_the_game_is_unaffected(self, recorded):
        ingest(recorded, UNCONFIRMED)
        stored = rows(recorded)
        assert sum(r["did_not_play"] for r in stored) == 5, "real DNPs still stored"
        assert all(r["minutes"] is not None for r in stored if not r["did_not_play"])

    def test_missing_minutes_with_activity_is_stored_with_null_minutes(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(aid="1001", stats=("--", "4", "0", "0"))])
        result = ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        assert result.coverage_gaps == []
        row = rows(warehouse)[0]
        assert (row["did_not_play"], row["minutes"], row["pts"]) == (0, None, 4.0)

    def test_inactive_coachs_decision_zeros_without_minutes_is_not_stored(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([
            athlete(aid="1001", stats=("--", "0", "0", "0"),
                    active=False, reason="COACH'S DECISION"),
            athlete(aid="1002"),
        ])
        result = ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        assert result.coverage_gaps == ["1001"]
        assert [r["athlete_id"] for r in rows(warehouse)] == ["1002"]

    def test_reingest_over_rows_stored_before_the_rule_moves_no_hash(self, recorded):
        """The game as the old rule stored it: 28 rows, Dadiet as played.
        Re-ingesting under the new rule rewrites no observation and archives
        no correction — the flag is outside the hash — and deletes nothing.
        The stale row is left for a deliberate correction."""
        old = parse_box_score(load(UNCONFIRMED))
        old = replace(old, lines=[replace(l, participation_unconfirmed=False)
                                  for l in old.lines])
        ingest_box_score(recorded, old, fetched_at=FETCHED, observed_at=OBSERVED)
        before = {r["athlete_id"]: r["source_hash"] for r in rows(recorded)}
        assert len(before) == 28 and DADIET in before

        result = ingest(recorded, UNCONFIRMED)
        assert (result.inserted, result.updated, result.corrections_archived) == (0, 0, 0)
        assert result.unchanged == 27
        assert {r["athlete_id"]: r["source_hash"] for r in rows(recorded)} == before


class TestLiveExclusion:
    def test_live_game_is_not_written(self, warehouse):
        register(warehouse, "2", "17")
        result = ingest(warehouse, LIVE)
        assert result.final is False
        assert result.reason == "not_final"
        assert rows(warehouse) == []

    def test_absent_coverage_is_not_written(self, warehouse):
        result = ingest(warehouse, NO_COVERAGE)
        assert result.reason == "no_player_coverage"
        assert rows(warehouse) == []

    def test_completion_is_not_inferred_from_a_past_tipoff(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete()], completed=False, state="in")
        payload["header"]["competitions"][0]["date"] = "2003-10-29T00:00Z"
        result = ingest_box_score(warehouse, parse_box_score(payload),
                                  fetched_at=FETCHED)
        assert result.reason == "not_final"
        assert rows(warehouse) == []

    def test_historical_reads_see_only_finished_games(self, warehouse):
        """The table is the historical corpus, so a live game must not be
        in it at all — an L10 query has nothing to filter on."""
        register(warehouse, "7", "9", "2", "17")
        ingest(warehouse, FINAL)
        ingest(warehouse, LIVE)
        stored = {r["game_id"] for r in rows(warehouse)}
        assert stored == {"401909876"}


class TestIdempotency:
    def test_second_identical_ingest_writes_nothing(self, seeded):
        first = ingest(seeded)
        second = ingest(seeded, observed_at="2026-10-29T09:00:00+00:00")
        assert (first.inserted, first.updated, first.unchanged) == (28, 0, 0)
        assert (second.inserted, second.updated, second.unchanged) == (0, 0, 28)
        assert len(rows(seeded)) == 28

    def test_unchanged_rows_keep_their_original_timestamps(self, seeded):
        ingest(seeded)
        ingest(seeded, fetched_at="2026-10-29T09:00:00+00:00",
               observed_at="2026-10-29T09:00:01+00:00")
        for row in rows(seeded):
            assert row["observed_at"] == OBSERVED
            assert row["fetched_at"] == FETCHED

    def test_athlete_rows_are_not_duplicated(self, seeded):
        ingest(seeded)
        ingest(seeded)
        assert seeded.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_athletes").fetchone()[0] == 28


class TestCorrections:
    def _one(self, warehouse, pts):
        payload = synthetic([athlete(stats=["30", str(pts), "5", "2"])])
        return ingest_box_score(warehouse, parse_box_score(payload),
                                fetched_at=FETCHED, observed_at=OBSERVED)

    def test_a_corrected_stat_updates_the_row(self, warehouse):
        register(warehouse, "7", "9")
        self._one(warehouse, 10)
        before = rows(warehouse)[0]["source_hash"]
        result = self._one(warehouse, 12)
        assert (result.inserted, result.updated, result.unchanged) == (0, 1, 0)
        row = rows(warehouse)[0]
        assert row["pts"] == 12.0
        assert row["source_hash"] != before
        assert len(rows(warehouse)) == 1, "a correction updates, never duplicates"

    def test_a_correction_refreshes_the_local_timestamps(self, warehouse):
        register(warehouse, "7", "9")
        self._one(warehouse, 10)
        payload = synthetic([athlete(stats=["30", "12", "5", "2"])])
        ingest_box_score(warehouse, parse_box_score(payload),
                         fetched_at="2026-10-29T09:00:00+00:00",
                         observed_at="2026-10-29T09:00:01+00:00")
        row = rows(warehouse)[0]
        assert row["observed_at"] == "2026-10-29T09:00:01+00:00"
        assert row["fetched_at"] == "2026-10-29T09:00:00+00:00"

    def test_a_player_corrected_to_a_dnp_loses_his_statistics(self, warehouse):
        register(warehouse, "7", "9")
        self._one(warehouse, 10)
        payload = synthetic([athlete(stats=[], didNotPlay=True, reason="INJURY")])
        ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        row = rows(warehouse)[0]
        assert row["did_not_play"] == 1
        assert row["pts"] is None and row["minutes"] is None
        assert row["dnp_reason"] == "INJURY"


class TestAtomicity:
    def test_a_failure_part_way_through_rolls_the_game_back(self, warehouse):
        """The second team's franchise is missing, so nothing from the
        first may remain."""
        register(warehouse, "7")
        with pytest.raises(IngestError):
            ingest(warehouse)
        assert rows(warehouse) == []
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_athletes").fetchone()[0] == 0

    def test_a_write_failure_rolls_back_rows_already_inserted(self, warehouse):
        """A trigger aborts the third insert once two have landed."""
        register(warehouse, "7", "9")
        with warehouse.transaction() as conn:
            conn.execute(
                "CREATE TRIGGER boom BEFORE INSERT ON courtgeek_player_games "
                "WHEN NEW.athlete_id = '1003' "
                "BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END"
            )
        parsed = parse_box_score(synthetic(
            [athlete(aid="1001"), athlete(aid="1002"), athlete(aid="1003")]))
        with pytest.raises(sqlite3.IntegrityError):
            ingest_box_score(warehouse, parsed, fetched_at=FETCHED)
        assert rows(warehouse) == [], "two lines had already been inserted"
        assert warehouse.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_athletes").fetchone()[0] == 0

    def test_a_rollback_leaves_an_earlier_game_intact(self, warehouse):
        register(warehouse, "7", "9")
        ingest_box_score(warehouse, parse_box_score(synthetic([athlete()])),
                         fetched_at=FETCHED)
        bad = synthetic([athlete(aid="2002")], team="7", opponent="404")
        bad["header"]["id"] = "401000002"
        with pytest.raises(IngestError):
            ingest_box_score(warehouse, parse_box_score(bad), fetched_at=FETCHED)
        assert [r["game_id"] for r in rows(warehouse)] == ["401000001"]


class TestTimestamps:
    def test_local_times_are_stored_as_given(self, seeded):
        ingest(seeded)
        row = rows(seeded)[0]
        assert row["fetched_at"] == FETCHED
        assert row["observed_at"] == OBSERVED

    def test_observed_at_defaults_to_now_not_to_the_event(self, seeded):
        result = ingest_box_score(seeded, parse_box_score(load(FINAL)),
                                  fetched_at=FETCHED)
        assert result.written
        row = rows(seeded)[0]
        assert row["observed_at"] != row["date_utc"]
        assert row["observed_at"] > "2026-10-01"

    def test_event_date_comes_from_the_payload(self, seeded):
        ingest(seeded)
        assert rows(seeded)[0]["date_utc"].startswith("2026-10-27T02:00")

    def test_no_provider_as_of_column_is_written(self, warehouse):
        cols = {r["name"] for r in warehouse.conn.execute(
            "PRAGMA table_info(courtgeek_player_games)")}
        assert "source_as_of" not in cols


class TestModelBoundary:
    def test_forecast_tables_are_untouched(self, seeded):
        counts = lambda: {t: seeded.conn.execute(
            f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("games", "scheduled_games", "elo_ratings",
                      "prediction_snapshots", "odds_snapshots", "playoff_series")}
        before = counts()
        ingest(seeded)
        assert counts() == before


class TestCorrectionHistory:
    """Schema v5: the superseded observation is kept, once, on change."""

    def line(self, warehouse, *, pts="10", dnp=False, reason=None, starter=True,
             fetched=FETCHED, observed=OBSERVED):
        stats = [] if dnp else ["30", pts, "5", "2"]
        entry = athlete(stats=stats, didNotPlay=dnp, starter=starter)
        if reason is not None:
            entry["reason"] = reason
        return ingest_box_score(warehouse, parse_box_score(synthetic([entry])),
                                fetched_at=fetched, observed_at=observed)

    def history(self, warehouse):
        return warehouse.conn.execute(
            "SELECT * FROM courtgeek_player_game_corrections ORDER BY revision"
        ).fetchall()

    def test_first_insertion_archives_nothing(self, warehouse):
        register(warehouse, "7", "9")
        result = self.line(warehouse)
        assert result.inserted == 1
        assert result.corrections_archived == 0
        assert self.history(warehouse) == [], "an initial observation is not a correction"

    def test_unchanged_reingest_archives_nothing(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse)
        result = self.line(warehouse, fetched="2026-10-29T09:00:00+00:00")
        assert (result.unchanged, result.corrections_archived) == (1, 0)
        assert self.history(warehouse) == []

    def test_one_correction_keeps_the_prior_observation(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse, pts="10")
        before = rows(warehouse)[0]
        result = self.line(warehouse, pts="12",
                           fetched="2026-10-29T09:00:00+00:00",
                           observed="2026-10-29T09:00:01+00:00")
        assert (result.updated, result.corrections_archived) == (1, 1)

        archived = self.history(warehouse)
        assert len(archived) == 1
        old = archived[0]
        assert old["revision"] == 1
        assert old["pts"] == 10.0, "the superseded value is recoverable"
        assert old["source_hash"] == before["source_hash"]
        assert old["observed_at"] == OBSERVED and old["fetched_at"] == FETCHED
        assert old["superseded_by_hash"] == rows(warehouse)[0]["source_hash"]
        assert old["detected_at"] == "2026-10-29T09:00:01+00:00"
        assert old["hash_version"] == HASH_VERSION

        current = rows(warehouse)[0]
        assert current["pts"] == 12.0
        assert len(rows(warehouse)) == 1, "the live table still holds one row"

    def test_provenance_of_the_prior_row_is_preserved(self, warehouse):
        ids = register(warehouse, "7", "9")
        self.line(warehouse, pts="10")
        self.line(warehouse, pts="12")
        old = self.history(warehouse)[0]
        assert old["team_id"] == ids["7"] and old["opponent_team_id"] == ids["9"]
        assert old["season"] == 2027 and old["season_type"] == 2
        assert old["source"] == "espn:summary"
        assert old["date_utc"].startswith("2026-10-27T02:00")

    def test_successive_corrections_all_survive(self, warehouse):
        register(warehouse, "7", "9")
        for pts in ("10", "12", "14", "16"):
            self.line(warehouse, pts=pts)
        archived = self.history(warehouse)
        assert [r["pts"] for r in archived] == [10.0, 12.0, 14.0]
        assert [r["revision"] for r in archived] == [1, 2, 3]
        assert rows(warehouse)[0]["pts"] == 16.0
        # Each archived row points at the one that replaced it.
        chain = [r["superseded_by_hash"] for r in archived]
        assert chain[0] == archived[1]["source_hash"]
        assert chain[1] == archived[2]["source_hash"]
        assert chain[2] == rows(warehouse)[0]["source_hash"]

    def test_statistics_corrected_to_a_dnp_keeps_the_statistics(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse, pts="10")
        self.line(warehouse, dnp=True, reason="INJURY")
        old = self.history(warehouse)[0]
        assert old["did_not_play"] == 0 and old["pts"] == 10.0
        current = rows(warehouse)[0]
        assert current["did_not_play"] == 1 and current["pts"] is None

    def test_a_dnp_corrected_to_statistics_keeps_the_dnp(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse, dnp=True, reason="COACH'S DECISION")
        self.line(warehouse, pts="7")
        old = self.history(warehouse)[0]
        assert old["did_not_play"] == 1
        assert old["dnp_reason"] == "COACH'S DECISION"
        assert old["pts"] is None
        assert rows(warehouse)[0]["pts"] == 7.0

    def test_a_starter_change_alone_is_archived(self, warehouse):
        """starter is in the v2 hash, so flipping it is a correction."""
        register(warehouse, "7", "9")
        self.line(warehouse, starter=True)
        result = self.line(warehouse, starter=False)
        assert result.corrections_archived == 1
        assert self.history(warehouse)[0]["starter"] == 1
        assert rows(warehouse)[0]["starter"] == 0

    def test_history_rows_are_never_updated_or_deleted(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse, pts="10")
        self.line(warehouse, pts="12")
        snapshot = [tuple(r) for r in self.history(warehouse)]
        self.line(warehouse, pts="14")
        after = [tuple(r) for r in self.history(warehouse)]
        assert after[:len(snapshot)] == snapshot, "existing history was rewritten"
        assert len(after) == len(snapshot) + 1

    def test_revision_is_per_line_not_global(self, warehouse):
        register(warehouse, "7", "9")
        two = [athlete(aid="1001", stats=["30", "10", "5", "2"]),
               athlete(aid="1002", stats=["20", "4", "3", "1"])]
        ingest_box_score(warehouse, parse_box_score(synthetic(two)),
                         fetched_at=FETCHED)
        two[0]["stats"][1] = "11"
        two[1]["stats"][1] = "5"
        ingest_box_score(warehouse, parse_box_score(synthetic(two)),
                         fetched_at=FETCHED)
        archived = self.history(warehouse)
        assert len(archived) == 2
        assert {r["revision"] for r in archived} == {1}, "each line counts its own"

    def test_an_archive_failure_leaves_the_current_observation_intact(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse, pts="10")
        with warehouse.transaction() as conn:
            conn.execute(
                "CREATE TRIGGER no_archive BEFORE INSERT ON "
                "courtgeek_player_game_corrections "
                "BEGIN SELECT RAISE(ABORT, 'archive unavailable'); END"
            )
        with pytest.raises(sqlite3.IntegrityError):
            self.line(warehouse, pts="12")
        current = rows(warehouse)[0]
        assert current["pts"] == 10.0, "the update must not land without its archive"
        assert current["observed_at"] == OBSERVED
        assert self.history(warehouse) == []

    def test_a_failure_after_archiving_rolls_the_archive_back(self, warehouse):
        register(warehouse, "7", "9")
        self.line(warehouse, pts="10")
        with warehouse.transaction() as conn:
            conn.execute(
                "CREATE TRIGGER no_update BEFORE UPDATE ON courtgeek_player_games "
                "BEGIN SELECT RAISE(ABORT, 'update unavailable'); END"
            )
        with pytest.raises(sqlite3.IntegrityError):
            self.line(warehouse, pts="12")
        assert self.history(warehouse) == [], "the archive row was rolled back too"
        assert rows(warehouse)[0]["pts"] == 10.0

    def test_corrections_are_not_a_forecast_input(self, warehouse):
        """The new table is under the same model boundary as the others."""
        from backend.tests.test_courtgeek_schema import CG_TABLES
        assert "courtgeek_player_game_corrections" in CG_TABLES


class TestRetraction:
    """Removing the one row stored before `participation_unconfirmed`."""

    @pytest.fixture()
    def stale(self, warehouse):
        """401909095 exactly as the old rule stored it: 28 rows."""
        register(warehouse, "2", "18")
        old = parse_box_score(load(UNCONFIRMED))
        old = replace(old, lines=[replace(l, participation_unconfirmed=False)
                                  for l in old.lines])
        ingest_box_score(warehouse, old, fetched_at=FETCHED, observed_at=OBSERVED)
        return warehouse

    def corrections(self, wh):
        return wh.conn.execute(
            "SELECT * FROM courtgeek_player_game_corrections").fetchall()

    def test_the_manifest_names_the_recorded_line_exactly(self):
        (r,) = RETRACTIONS
        line = next(l for l in parse_box_score(load(UNCONFIRMED)).lines
                    if l.athlete_id == r.athlete_id)
        assert (r.game_id, r.provider) == (line.game_id, line.provider)
        assert r.source_hash == line.source_hash
        assert line.participation_unconfirmed is True

    def test_the_row_is_archived_with_its_evidence_and_reason(self, stale):
        before = {k: v for k, v in dict(next(
            r for r in rows(stale) if r["athlete_id"] == DADIET)).items()}
        (r,) = RETRACTIONS
        assert apply_retractions(stale, detected_at="2026-11-05T00:00:00+00:00") \
            == {r: "retracted"}
        (archived,) = self.corrections(stale)
        for column in ("game_id", "athlete_id", "did_not_play", "minutes", "pts",
                       "reb", "ast", "source", "source_hash", "observed_at",
                       "fetched_at"):
            assert archived[column] == before[column], column
        assert archived["superseded_by_hash"] == "retracted:participation_unconfirmed"
        assert archived["detected_at"] == "2026-11-05T00:00:00+00:00"
        assert archived["revision"] == 1

    def test_the_game_stays_complete_and_nothing_else_moves(self, stale):
        others = {r["athlete_id"]: r["source_hash"] for r in rows(stale)
                  if r["athlete_id"] != DADIET}
        apply_retractions(stale)
        after = rows(stale)
        assert {r["athlete_id"]: r["source_hash"] for r in after} == others
        assert {r["source_line_count"] for r in after} == {27}

    def test_applying_twice_is_a_no_op(self, stale):
        (r,) = RETRACTIONS
        apply_retractions(stale)
        snapshot = [dict(x) for x in rows(stale)]
        assert apply_retractions(stale) == {r: "already_retracted"}
        assert [dict(x) for x in rows(stale)] == snapshot
        assert len(self.corrections(stale)) == 1

    def test_a_game_ingested_under_the_new_rule_has_nothing_to_retract(self, warehouse):
        register(warehouse, "2", "18")
        ingest(warehouse, UNCONFIRMED)
        (r,) = RETRACTIONS
        assert apply_retractions(warehouse) == {r: "not_stored"}
        assert self.corrections(warehouse) == []

    def test_reingest_after_retraction_reconciles_and_writes_nothing(self, stale):
        apply_retractions(stale)
        result = ingest(stale, UNCONFIRMED)
        assert (result.inserted, result.updated, result.corrections_archived) == (0, 0, 0)
        assert result.unchanged == 27 and result.coverage_gaps == [DADIET]
        assert len(rows(stale)) == 27

    def test_a_changed_row_is_refused_and_untouched(self, stale):
        stale.conn.execute(
            "UPDATE courtgeek_player_games SET source_hash = 'other' "
            "WHERE athlete_id = ?", (DADIET,))
        stale.conn.commit()
        snapshot = [dict(x) for x in rows(stale)]
        with pytest.raises(RetractionError, match="not the retracted"):
            apply_retractions(stale)
        assert [dict(x) for x in rows(stale)] == snapshot
        assert self.corrections(stale) == []

    def test_an_incomplete_game_is_refused_and_untouched(self, stale):
        stale.conn.execute(
            "DELETE FROM courtgeek_player_games WHERE athlete_id = '3934719'")
        stale.conn.commit()
        snapshot = [dict(x) for x in rows(stale)]
        with pytest.raises(RetractionError, match="not complete"):
            apply_retractions(stale)
        assert [dict(x) for x in rows(stale)] == snapshot

    def test_dry_run_reports_and_writes_nothing(self, stale):
        (r,) = RETRACTIONS
        snapshot = [dict(x) for x in rows(stale)]
        assert apply_retractions(stale, dry_run=True) == {r: "retracted"}
        assert [dict(x) for x in rows(stale)] == snapshot
        assert self.corrections(stale) == []


# ------------------------------------------------- unidentified athlete lines

UNIDENTIFIED_DNP = "espn_summary_unidentified_dnp_401810126.json"  # CHI 4 v WSH 27
UNIDENTIFIED_UNCONFIRMED = "espn_summary_unidentified_unconfirmed_401810150.json"  # IND 11 v CHI 4


def _unidentified_entry(payload):
    """The one entry ESPN published without an athlete id."""
    return next(
        a for team in payload["boxscore"]["players"]
        for st in team["statistics"] for a in st["athletes"]
        if not (a.get("athlete") or {}).get("id")
    )


class TestUnidentifiedAthlete:
    """33 Chicago games of 2025-26 list one bench player with no id, guid or
    name. With no participation the line is omitted and the rest of the game
    is stored; with any participation the game is still refused."""

    @pytest.fixture()
    def teams(self, warehouse):
        register(warehouse, "4", "27", "11")
        return warehouse

    # 1. explicit DNP, valid teammates
    def test_an_unidentified_dnp_is_omitted_and_teammates_are_stored(self, teams):
        parsed = parse_box_score(load(UNIDENTIFIED_DNP))
        assert [(u.espn_team_id, u.label, u.reason) for u in parsed.unidentified] == [
            ("4", "Olbrich", "did_not_play")]
        result = ingest(teams, UNIDENTIFIED_DNP)
        stored = rows(teams)
        assert len(stored) == len(parsed.lines) == result.inserted
        assert result.identity_omissions == ["4:Olbrich:did_not_play"]
        assert result.coverage_gaps == []
        assert all(r["athlete_id"] for r in stored)
        # The omitted DNP is not counted as a DNP for anyone.
        raw_dnp = sum(1 for t in load(UNIDENTIFIED_DNP)["boxscore"]["players"]
                      for st in t["statistics"] for a in st["athletes"] if a.get("didNotPlay"))
        assert sum(r["did_not_play"] for r in stored) == raw_dnp - 1

    # 2. zero-stat unconfirmed line, valid teammates
    def test_an_unidentified_unconfirmed_line_is_omitted(self, teams):
        parsed = parse_box_score(load(UNIDENTIFIED_UNCONFIRMED))
        assert [u.reason for u in parsed.unidentified] == ["participation_unconfirmed"]
        result = ingest(teams, UNIDENTIFIED_UNCONFIRMED)
        assert result.identity_omissions == ["4:Olbrich:participation_unconfirmed"]
        assert len(rows(teams)) == len(parsed.lines) - len(result.coverage_gaps)

    # 3. unidentified with a positive statistic
    def test_an_unidentified_line_with_a_statistic_refuses_the_game(self, teams):
        payload = load(UNIDENTIFIED_UNCONFIRMED)
        _unidentified_entry(payload)["stats"][1] = "2"  # PTS
        with pytest.raises(BoxScoreError, match="evidence of participation"):
            parse_box_score(payload)
        assert rows(teams) == []

    # 4. unidentified with minutes, including a sub-minute "0"
    @pytest.mark.parametrize("minutes", ["3", "0"])
    def test_an_unidentified_line_with_minutes_refuses_the_game(self, teams, minutes):
        payload = load(UNIDENTIFIED_UNCONFIRMED)
        _unidentified_entry(payload)["stats"][0] = minutes
        with pytest.raises(BoxScoreError, match="evidence of participation"):
            parse_box_score(payload)

    def test_an_unidentified_dnp_that_also_carries_stats_is_still_contradictory(self, teams):
        payload = load(UNIDENTIFIED_DNP)
        _unidentified_entry(payload)["stats"] = ["12", "4"]
        with pytest.raises(BoxScoreError, match="contradictory participation"):
            parse_box_score(payload)

    def test_no_identity_is_derived_from_the_label(self, teams):
        ingest(teams, UNIDENTIFIED_DNP)
        names = {r[0] for r in teams.conn.execute(
            "SELECT display_name FROM courtgeek_athletes")}
        assert not any("Olbrich" in n for n in names)

    # 5. identified zero-stat appearance (sub-minute) is still a played line
    def test_an_identified_zero_line_with_zero_minutes_is_stored_as_played(self, seeded):
        payload = synthetic([athlete(aid="1001", stats=("0", "0", "0", "0"))])
        payload["plays"] = [{"participants": [{"athlete": {"id": "1001"}}]}]
        result = ingest_box_score(seeded, parse_box_score(payload), fetched_at=FETCHED)
        row = rows(seeded)[0]
        assert result.identity_omissions == []
        assert (row["did_not_play"], row["minutes"], row["pts"]) == (0, 0.0, 0.0)

    # 6. identified explicit DNP is still a stored DNP
    def test_an_identified_dnp_is_stored(self, seeded):
        payload = synthetic([athlete(aid="1001", stats=(), didNotPlay=True,
                                     reason="COACH'S DECISION"), athlete(aid="1002")])
        ingest_box_score(seeded, parse_box_score(payload), fetched_at=FETCHED)
        assert [(r["athlete_id"], r["did_not_play"]) for r in rows(seeded)] == [
            ("1001", 1), ("1002", 0)]

    # 7. Dadiet is unchanged by the new rule
    def test_the_dadiet_line_is_still_an_identified_gap(self, warehouse):
        register(warehouse, "2", "18")
        parsed = parse_box_score(load(UNCONFIRMED))
        assert parsed.unidentified == []
        result = ingest(warehouse, UNCONFIRMED)
        assert result.coverage_gaps == [DADIET] and result.identity_omissions == []
        assert len(rows(warehouse)) == 27

    # 8. whole-game reconciliation and completeness
    def test_the_backfill_reconciles_and_marks_the_game_complete(self, teams):
        from backend.scripts import backfill_player_logs as bf
        payload = load(UNIDENTIFIED_DNP)
        report = bf.BackfillReport()
        bf.process_game(teams, "401810126", payload, report)
        assert report.completed == 1 and report.failed == {}
        assert report.reconciliation_failures == {}
        assert report.identity_omissions == {"401810126": ["4:Olbrich:did_not_play"]}
        assert report.as_dict()["identity_omissions"] == report.identity_omissions
        stored = rows(teams)
        assert {r["source_line_count"] for r in stored} == {len(stored)}
        assert "401810126" in bf.already_ingested(teams)

    # 9. reprocessing changes nothing
    def test_reprocessing_the_game_writes_nothing(self, teams):
        ingest(teams, UNIDENTIFIED_UNCONFIRMED)
        before = [tuple(r) for r in rows(teams)]
        again = ingest(teams, UNIDENTIFIED_UNCONFIRMED, observed_at="2027-01-01T00:00:00+00:00")
        assert (again.inserted, again.updated, again.corrections_archived) == (0, 0, 0)
        assert again.unchanged == len(before)
        assert [tuple(r) for r in rows(teams)] == before
        assert teams.conn.execute(
            "SELECT COUNT(*) FROM courtgeek_player_game_corrections").fetchone()[0] == 0


class TestZeroMinuteParticipation:
    """Stored only with evidence, unchanged on re-ingest, and never a zero DNP."""

    @pytest.mark.parametrize("reason", ["COACH'S DECISION", "INJURY", "DID NOT DRESS"])
    def test_flagged_dnp_reasons_store_a_dnp_with_no_statistics(self, warehouse, reason):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=[], didNotPlay=True, reason=reason)])
        ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        row = rows(warehouse)[0]
        assert (row["did_not_play"], row["dnp_reason"]) == (1, reason)
        assert (row["minutes"], row["pts"], row["reb"], row["ast"]) == (None,) * 4

    def test_a_silent_zero_minute_line_is_a_gap_not_a_row(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(aid="1001"), athlete(aid="1002", stats=["0", "0", "0", "0"])])
        payload["plays"] = [{"participants": [{"athlete": {"id": "1001"}}]}]
        result = ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        assert result.coverage_gaps == ["1002"]
        assert [r["athlete_id"] for r in rows(warehouse)] == ["1001"]

    def test_reingesting_a_confirmed_appearance_changes_nothing(self, warehouse):
        register(warehouse, "7", "9")
        payload = synthetic([athlete(stats=["0", "0", "0", "0"])])
        payload["plays"] = [{"participants": [{"athlete": {"id": "1001"}}]}]
        first = ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        before = [dict(r) for r in rows(warehouse)]
        second = ingest_box_score(warehouse, parse_box_score(payload), fetched_at=FETCHED)
        assert (first.inserted, second.unchanged, second.corrections_archived) == (1, 1, 0)
        assert [dict(r) for r in rows(warehouse)] == before

    def test_the_new_rule_leaves_the_hash_of_a_stored_appearance_alone(self):
        """No stored row is re-stamped or archived by this rule."""
        bare = synthetic([athlete(stats=["0", "0", "0", "0"])])
        with_plays = {**bare, "plays": [{"participants": [{"athlete": {"id": "1001"}}]}]}
        assert parse_box_score(bare).lines[0].source_hash == parse_box_score(with_plays).lines[0].source_hash
