"""The ESPN player box-score parser.

Fixtures are real captured responses (see `fixtures/README.md`). Where a
case ESPN has not handed us is needed — an ejection, a duplicate athlete, a
blank value — the input is a small synthetic dict, built here and clearly
named as such. None of those are presented as recorded ESPN responses.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from backend.services.data.player_box import (
    HASH_VERSION,
    BoxScoreError,
    ParsedBoxScore,
    observation_hash,
    parse_box_score,
    parse_minutes,
    provider_id,
)

FIXTURES = Path(__file__).parent / "fixtures"

FINAL = "espn_summary_final_401909876.json"
LIVE = "espn_summary_live_401909877.json"
NO_COVERAGE = "espn_summary_nocoverage_231005006.json"
S2004 = "espn_summary_s2004reg_231028020.json"
S2016 = "espn_summary_s2016_400830080.json"
S2024 = "espn_summary_s2024_401591869.json"
ALL = (FINAL, LIVE, NO_COVERAGE, S2004, S2016, S2024)


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def parsed(name: str) -> ParsedBoxScore:
    return parse_box_score(load(name))


def synthetic(**over) -> dict:
    """A minimal hand-built payload. Not a captured ESPN response."""
    athlete = {
        "athlete": {"id": "1001", "guid": "g-1001", "displayName": "Test Player",
                    "shortName": "T. Player"},
        "starter": True, "didNotPlay": False, "ejected": False, "reason": None,
        "stats": ["30", "10", "0-0", "0-0", "0-0", "5", "0", "0", "0", "0", "0", "0", "0", "0"],
    }
    athlete.update(over.pop("athlete_over", {}))
    payload = {
        "header": {
            "id": "401000001",
            "season": {"year": 2027, "type": 2},
            "competitions": [{
                "date": "2026-10-27T02:00Z",
                "status": {"type": {"state": "post", "completed": True}},
                "competitors": [{"team": {"id": "7"}}, {"team": {"id": "9"}}],
            }],
        },
        "boxscore": {"players": [{
            "team": {"id": "7"},
            "statistics": [{
                "names": ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO",
                          "STL", "BLK", "OREB", "DREB", "PF", "+/-"],
                "keys": ["minutes", "points", "fieldGoalsMade-fieldGoalsAttempted",
                         "threePointFieldGoalsMade-threePointFieldGoalsAttempted",
                         "freeThrowsMade-freeThrowsAttempted", "rebounds", "assists",
                         "turnovers", "steals", "blocks", "offensiveRebounds",
                         "defensiveRebounds", "fouls", "plusMinus"],
                "athletes": [athlete],
            }],
        }]},
    }
    for path, value in over.items():
        payload = _set(payload, path.split("__"), value)
    return payload


def _set(obj, path, value):
    out = copy.deepcopy(obj)
    cursor = out
    for part in path[:-1]:
        cursor = cursor[int(part)] if part.isdigit() else cursor[part]
    last = path[-1]
    if value is _DELETE:
        del cursor[int(last) if last.isdigit() else last]
    else:
        cursor[int(last) if last.isdigit() else last] = value
    return out


_DELETE = object()


class TestProviderId:
    @pytest.mark.parametrize("value", ["1", "401909876", 7, "9"])
    def test_accepts(self, value):
        assert provider_id(value) is not None

    @pytest.mark.parametrize(
        "value", ["0", "01", "", "-1", "1.5", "abc", None, True, False, "1" * 17, {}, []],
    )
    def test_rejects(self, value):
        assert provider_id(value) is None


class TestMinutes:
    @pytest.mark.parametrize("value,expected", [("30", 30.0), ("0", 0.0), (34, 34.0)])
    def test_plain_integer(self, value, expected):
        assert parse_minutes(value) == expected

    def test_absent_is_none(self):
        assert parse_minutes(None) is None
        assert parse_minutes("") is None
        assert parse_minutes("--") is None

    def test_mmss(self):
        assert parse_minutes("12:30") == pytest.approx(12.5)

    def test_unrecognised_raises_rather_than_dropping_the_value(self):
        with pytest.raises(BoxScoreError):
            parse_minutes("half")


class TestRealFixtures:
    @pytest.mark.parametrize("name", ALL)
    def test_every_fixture_parses(self, name):
        assert parse_box_score(load(name)).game_id

    def test_completed_game(self):
        box = parsed(FINAL)
        assert (box.state, box.completed, box.is_final) == ("post", True, True)
        assert box.has_player_coverage
        assert len(box.lines) == 28
        assert box.season == 2027 and box.season_type == 2
        assert box.date_utc.startswith("2026-10-27T02:00")

    def test_live_game_is_not_final(self):
        box = parsed(LIVE)
        assert (box.state, box.completed) == ("in", False)
        assert box.is_final is False, "a game in progress is not storable as a result"
        assert box.has_player_coverage

    def test_absent_coverage_is_not_a_game_of_zeros(self):
        box = parsed(NO_COVERAGE)
        assert box.is_final is True
        assert box.has_player_coverage is False
        assert box.lines == []

    def test_opponent_resolved_from_the_payload(self):
        box = parsed(FINAL)
        teams = {line.espn_team_id for line in box.lines}
        assert len(teams) == 2
        for line in box.lines:
            assert line.espn_opponent_team_id in teams - {line.espn_team_id}

    def test_dnp_lines_carry_no_statistics(self):
        box = parsed(LIVE)
        dnps = [line for line in box.lines if line.did_not_play]
        assert len(dnps) == 9
        for line in dnps:
            assert (line.minutes, line.pts, line.reb, line.ast) == (None, None, None, None)
            assert line.dnp_reason == "COACH'S DECISION"

    def test_active_lines_carry_statistics(self):
        box = parsed(FINAL)
        active = [line for line in box.lines if not line.did_not_play]
        assert active
        for line in active:
            assert line.minutes is not None and line.pts is not None

    def test_a_genuine_zero_survives(self):
        """2004 fixture has players with 0 assists. NULL would lose that."""
        box = parsed(S2004)
        zeros = [l for l in box.lines if not l.did_not_play and l.ast == 0.0]
        assert zeros, "expected at least one authentic zero"
        assert all(l.ast is not None for l in zeros)

    @pytest.mark.parametrize("name", [FINAL, LIVE, S2004, S2016, S2024])
    def test_no_duplicate_athletes_and_every_line_named(self, name):
        box = parse_box_score(load(name))
        keys = [(l.provider, l.athlete_id) for l in box.lines]
        assert len(keys) == len(set(keys))
        assert all(l.athlete_id and l.espn_team_id for l in box.lines)

    @pytest.mark.parametrize("name", [FINAL, LIVE, S2004, S2016, S2024])
    def test_athlete_records_accompany_every_line(self, name):
        box = parse_box_score(load(name))
        assert len(box.athletes) == len(box.lines)
        assert all(a.display_name and a.provider == "espn" for a in box.athletes)

    def test_dnp_rows_are_exactly_the_flagged_ones(self):
        """Across every fixture, `didNotPlay` and an empty `stats` array
        agree. If that ever stops being true, this is where it shows."""
        for name in (FINAL, LIVE, S2004, S2016, S2024):
            box = parse_box_score(load(name))
            for line in box.lines:
                assert line.did_not_play == (not line.statistics_observed), name

    def test_parsing_is_deterministic(self):
        a, b = parsed(FINAL), parsed(FINAL)
        assert [l.source_hash for l in a.lines] == [l.source_hash for l in b.lines]


class TestZeroVersusMissing:
    def test_explicit_zero_is_zero(self):
        box = parse_box_score(synthetic(
            athlete_over={"stats": ["0", "0", "0-0", "0-0", "0-0", "0", "0",
                                    "0", "0", "0", "0", "0", "0", "0"]}))
        line = box.lines[0]
        assert (line.minutes, line.pts, line.reb, line.ast) == (0.0, 0.0, 0.0, 0.0)
        assert line.did_not_play is False

    def test_blank_string_is_missing_not_zero(self):
        box = parse_box_score(synthetic(
            athlete_over={"stats": ["30", "", "0-0", "0-0", "0-0", "5", "2",
                                    "0", "0", "0", "0", "0", "0", "0"]}))
        line = box.lines[0]
        assert line.pts is None, "an unpublished value must not become 0"
        assert line.minutes == 30.0 and line.reb == 5.0

    def test_short_stats_array_leaves_the_rest_missing(self):
        box = parse_box_score(synthetic(athlete_over={"stats": ["30", "10"]}))
        line = box.lines[0]
        assert (line.minutes, line.pts) == (30.0, 10.0)
        assert (line.reb, line.ast) == (None, None)


class TestDnp:
    def test_empty_stats_alone_is_not_a_dnp(self):
        """Missing coverage must not be recorded as a player sitting out.

        At row level an empty `stats` array is exactly what a game with no
        player coverage looks like, and three captured fixtures are such
        games. Without the provider's own flag this is unknown, not a DNP.
        """
        box = parse_box_score(synthetic(
            athlete_over={"stats": [], "didNotPlay": False, "reason": "INJURY"}))
        line = box.lines[0]
        assert line.did_not_play is False
        assert line.statistics_observed is False
        assert (line.minutes, line.pts, line.reb, line.ast) == (None, None, None, None)
        assert line.dnp_reason is None, "no DNP, so no DNP reason"

    def test_missing_didnotplay_key_is_not_a_dnp(self):
        base = synthetic()
        athlete = base["boxscore"]["players"][0]["statistics"][0]["athletes"][0]
        athlete["stats"] = []
        del athlete["didNotPlay"]
        assert parse_box_score(base).lines[0].did_not_play is False

    def test_flag_with_statistics_is_a_contradiction(self):
        """A DNP that also scored is the provider disagreeing with itself.
        Silently keeping the flag and dropping the values would make it
        unrecoverable downstream."""
        with pytest.raises(BoxScoreError, match="contradictory"):
            parse_box_score(synthetic(athlete_over={"didNotPlay": True}))

    def test_flag_with_blank_stats_is_still_a_dnp(self):
        """Padding, not participation."""
        line = parse_box_score(synthetic(
            athlete_over={"didNotPlay": True,
                          "stats": ["", "--", "", ""]})).lines[0]
        assert line.did_not_play is True
        assert line.statistics_observed is False

    def test_flag_with_empty_stats_is_a_dnp(self):
        box = parse_box_score(synthetic(
            athlete_over={"stats": [], "didNotPlay": True, "reason": "COACH'S DECISION"}))
        line = box.lines[0]
        assert line.did_not_play is True
        assert line.dnp_reason == "COACH'S DECISION"
        assert line.statistics_observed is False

    def test_active_false_is_not_dnp_evidence(self):
        """Measured: `active: false` appears on 85 fixture players who
        played, one of them for 28 minutes. It describes something else."""
        box = parse_box_score(synthetic(
            athlete_over={"active": False, "didNotPlay": False}))
        line = box.lines[0]
        assert line.did_not_play is False
        assert line.statistics_observed is True
        assert line.minutes == 30.0

    def test_reason_is_not_recorded_for_a_player_who_played(self):
        """ESPN sends "COACH'S DECISION" on active players too, so storing
        it unconditionally would label a 30-minute line a coach's decision."""
        line = parse_box_score(synthetic(
            athlete_over={"reason": "COACH'S DECISION"})).lines[0]
        assert line.did_not_play is False
        assert line.dnp_reason is None

    def test_flag_alone_is_a_dnp(self):
        box = parse_box_score(synthetic(
            athlete_over={"didNotPlay": True, "stats": []}))
        assert box.lines[0].did_not_play is True
        assert box.lines[0].pts is None

    def test_ejected_is_recorded_when_published(self):
        box = parse_box_score(synthetic(athlete_over={"ejected": True}))
        assert box.lines[0].ejected is True

    def test_absent_flags_are_unknown_not_false(self):
        """ESPN omitting `ejected` is not ESPN saying nobody was ejected."""
        base = synthetic()
        athlete = base["boxscore"]["players"][0]["statistics"][0]["athletes"][0]
        del athlete["starter"], athlete["ejected"]
        line = parse_box_score(base).lines[0]
        assert line.ejected is None
        assert line.starter is None


UNCONFIRMED = "espn_summary_unconfirmed_401909095.json"
#: Real line in UNCONFIRMED: not flagged, `--` minutes, every other cell zero,
#: and absent from the game's play-by-play.
DADIET = "5211983"

#: 14-column lines for the synthetic payload: MIN PTS FG 3PT FT REB AST TO
#: STL BLK OREB DREB PF +/-.
ALL_ZERO = ["0", "0", "0-0", "0-0", "0-0", "0", "0", "0", "0", "0", "0", "0", "0", "0"]


def _line(stats, **over):
    return parse_box_score(synthetic(athlete_over={"stats": stats, **over})).lines[0]


class TestParticipationEvidence:
    """Which provider fields say a player took the floor.

    Measured over 2,903 lines of 2026-27: `didNotPlay` is exact (489 rows,
    none with statistics); `active` is false on 1,338 players who logged
    minutes and "COACH'S DECISION" rides on 2,403 played lines, so neither
    says anything; "0" minutes marks a real sub-minute appearance; "--"
    minutes beside an all-zero line appears once, for a player absent from
    the play-by-play.
    """

    def test_the_recorded_case_is_unconfirmed_not_played_and_not_a_dnp(self):
        box = parsed(UNCONFIRMED)
        line = next(l for l in box.lines if l.athlete_id == DADIET)
        assert line.participation_unconfirmed is True
        assert line.did_not_play is False, "ESPN did not flag a DNP; none is invented"
        assert line.dnp_reason is None
        # The published values are kept as published — zeros stay zeros.
        assert (line.minutes, line.pts, line.reb, line.ast) == (None, 0.0, 0.0, 0.0)

    def test_it_is_the_only_unconfirmed_line_in_the_recorded_game(self):
        flagged = [l.athlete_id for l in parsed(UNCONFIRMED).lines
                   if l.participation_unconfirmed]
        assert flagged == [DADIET]

    @pytest.mark.parametrize("name", [n for n in ALL if n != NO_COVERAGE])
    def test_no_existing_fixture_line_changes_classification(self, name):
        assert not any(l.participation_unconfirmed for l in parsed(name).lines)

    def test_explicit_dnp_flag_is_a_dnp_not_unconfirmed(self):
        line = _line([], didNotPlay=True, reason="COACH'S DECISION", active=False)
        assert line.did_not_play is True
        assert line.participation_unconfirmed is False

    def test_inactive_coachs_decision_with_minutes_is_played(self):
        """A real line from the recorded game: `active: false`, "COACH'S
        DECISION", 34 minutes. Neither field is DNP evidence."""
        line = next(l for l in parsed(UNCONFIRMED).lines if l.athlete_id == "3934719")
        assert line.did_not_play is False
        assert line.participation_unconfirmed is False
        assert line.minutes == 34.0

    def test_inactive_coachs_decision_alone_does_not_make_a_dnp(self):
        line = _line(["--", *ALL_ZERO[1:]], active=False, reason="COACH'S DECISION")
        assert line.did_not_play is False
        assert line.participation_unconfirmed is True

    def test_genuine_zero_stat_appearance_is_played(self):
        """Minutes published: three minutes of nothing is still a game."""
        line = _line(["3", *ALL_ZERO[1:]])
        assert line.participation_unconfirmed is False
        assert (line.minutes, line.pts, line.reb, line.ast) == (3.0, 0.0, 0.0, 0.0)

    def test_zero_minutes_named_by_a_play_is_a_sub_minute_appearance(self):
        """ESPN writes "0" for players who entered for seconds."""
        line = parse_box_score(synthetic(
            athlete_over={"stats": ALL_ZERO},
            plays=[{"participants": [{"athlete": {"id": "1001"}}]}],
        )).lines[0]
        assert line.participation_unconfirmed is False
        assert line.minutes == 0.0

    def test_zero_minutes_absent_from_the_plays_is_unconfirmed(self):
        line = parse_box_score(synthetic(
            athlete_over={"stats": ALL_ZERO},
            plays=[{"participants": [{"athlete": {"id": "2002"}}]}],
        )).lines[0]
        assert line.participation_unconfirmed is True

    def test_zero_minutes_with_no_plays_published_is_unconfirmed(self):
        assert _line(ALL_ZERO).participation_unconfirmed is True

    def test_zero_minutes_with_a_plus_minus_is_played_without_plays(self):
        """Kevon Looney, 401909934: "0" minutes, +3, reason COACH'S DECISION."""
        line = _line([*ALL_ZERO[:-1], "+3"], reason="COACH'S DECISION", active=False)
        assert line.participation_unconfirmed is False
        assert line.did_not_play is False

    @pytest.mark.parametrize("index,value", [
        (1, "2"),       # points
        (2, "0-1"),     # a missed field-goal attempt
        (12, "1"),      # a personal foul
        (13, "-3"),     # plus-minus
    ])
    def test_missing_minutes_with_any_recorded_activity_is_played(self, index, value):
        stats = ["--", *ALL_ZERO[1:]]
        stats[index] = value
        line = _line(stats)
        assert line.participation_unconfirmed is False
        assert line.did_not_play is False
        assert line.minutes is None, "missing minutes stay missing"

    @pytest.mark.parametrize("zero", ["0", "0-0", "+0", "-0", "0.0"])
    def test_every_zero_form_is_no_evidence(self, zero):
        stats = ["--", *ALL_ZERO[1:]]
        stats[13] = zero
        assert _line(stats).participation_unconfirmed is True

    def test_no_statistics_and_no_flag_is_unconfirmed(self):
        line = _line([])
        assert line.participation_unconfirmed is True
        assert line.statistics_observed is False

    def test_flag_with_statistics_remains_a_contradiction(self):
        with pytest.raises(BoxScoreError, match="contradictory"):
            _line(["--", "2", *ALL_ZERO[2:]], didNotPlay=True)


class TestColumnResolution:
    def test_joined_on_keys_not_position(self):
        """Reordering the columns must move the values with them."""
        base = synthetic()
        stats = base["boxscore"]["players"][0]["statistics"][0]
        order = list(range(len(stats["keys"])))
        order[0], order[1] = order[1], order[0]          # swap MIN and PTS
        stats["keys"] = [stats["keys"][i] for i in order]
        stats["names"] = [stats["names"][i] for i in order]
        athlete = stats["athletes"][0]
        athlete["stats"] = [athlete["stats"][i] for i in order]
        line = parse_box_score(base).lines[0]
        assert (line.minutes, line.pts) == (30.0, 10.0)

    def test_falls_back_to_names_when_keys_absent(self):
        base = synthetic()
        del base["boxscore"]["players"][0]["statistics"][0]["keys"]
        line = parse_box_score(base).lines[0]
        assert (line.minutes, line.pts, line.reb, line.ast) == (30.0, 10.0, 5.0, 0.0)

    def test_no_columns_leaves_statistics_missing(self):
        base = synthetic()
        stats = base["boxscore"]["players"][0]["statistics"][0]
        del stats["keys"]
        stats["names"] = ["?"] * len(stats["names"])
        line = parse_box_score(base).lines[0]
        assert (line.minutes, line.pts, line.reb, line.ast) == (None, None, None, None)


class TestMalformed:
    @pytest.mark.parametrize("path,value", [
        ("header__id", "0"),
        ("header__id", "abc"),
        ("header__id", None),
        ("header__season__year", "2027"),
        ("header__season__type", None),
        ("header__competitions__0__date", ""),
        ("header__competitions__0__date", "not-a-date"),
        ("header__competitions__0__status__type__state", "finished"),
        ("header__competitions__0", []),
    ])
    def test_bad_header_raises(self, path, value):
        with pytest.raises(BoxScoreError):
            parse_box_score(synthetic(**{path: value}))

    @pytest.mark.parametrize("value", [None, "x", 123, []])
    def test_non_object_payload_raises(self, value):
        with pytest.raises(BoxScoreError):
            parse_box_score(value)

    def test_missing_header_raises(self):
        with pytest.raises(BoxScoreError):
            parse_box_score({"boxscore": {"players": []}})

    def test_bad_team_id_raises(self):
        with pytest.raises(BoxScoreError, match="team block"):
            parse_box_score(synthetic(boxscore__players__0__team__id="TBD"))

    def test_bad_athlete_id_raises(self):
        with pytest.raises(BoxScoreError, match="invalid id"):
            parse_box_score(synthetic(athlete_over={"athlete": {"id": "0", "displayName": "X"}}))

    def test_missing_display_name_raises(self):
        with pytest.raises(BoxScoreError, match="display name"):
            parse_box_score(synthetic(athlete_over={"athlete": {"id": "1001", "displayName": " "}}))

    def test_duplicate_athlete_raises(self):
        base = synthetic()
        stats = base["boxscore"]["players"][0]["statistics"][0]
        stats["athletes"].append(copy.deepcopy(stats["athletes"][0]))
        with pytest.raises(BoxScoreError, match="twice"):
            parse_box_score(base)

    def test_malformed_stats_raises(self):
        with pytest.raises(BoxScoreError, match="malformed stats"):
            parse_box_score(synthetic(athlete_over={"stats": {"pts": 10}}))

    def test_absent_boxscore_is_no_coverage_not_an_error(self):
        base = synthetic()
        del base["boxscore"]
        box = parse_box_score(base)
        assert box.has_player_coverage is False and box.lines == []

    def test_ambiguous_opponent_is_unknown_not_guessed(self):
        base = synthetic()
        base["header"]["competitions"][0]["competitors"] = [{"team": {"id": "7"}}]
        assert parse_box_score(base).lines[0].espn_opponent_team_id is None

    def test_identical_sides_do_not_resolve_an_opponent(self):
        base = synthetic()
        base["header"]["competitions"][0]["competitors"] = [
            {"team": {"id": "7"}}, {"team": {"id": "7"}}]
        assert parse_box_score(base).lines[0].espn_opponent_team_id is None


class TestSourceHash:
    def _h(self, **over):
        base = dict(game_id="1", provider="espn", athlete_id="2", espn_team_id="3",
                    did_not_play=False, dnp_reason=None, starter=True, ejected=False,
                    minutes=30.0, pts=10.0, reb=5.0, ast=2.0)
        base.update(over)
        return observation_hash(**base)

    def test_stable_across_calls(self):
        assert self._h() == self._h()

    def test_stable_across_key_order_and_numeric_form(self):
        """Equivalent payloads hash the same."""
        a = parse_box_score(synthetic()).lines[0].source_hash
        reordered = synthetic()
        athlete = reordered["boxscore"]["players"][0]["statistics"][0]["athletes"][0]
        reordered["boxscore"]["players"][0]["statistics"][0]["athletes"][0] = dict(
            reversed(list(athlete.items()))
        )
        assert parse_box_score(reordered).lines[0].source_hash == a

        numeric = synthetic(athlete_over={"stats": [30, 10, "0-0", "0-0", "0-0", 5, 0,
                                                    0, 0, 0, 0, 0, 0, 0]})
        assert parse_box_score(numeric).lines[0].source_hash == a

    @pytest.mark.parametrize("field,value", [
        ("pts", 11.0), ("reb", 6.0), ("ast", 3.0), ("minutes", 31.0),
        ("did_not_play", True), ("dnp_reason", "INJURY"),
        ("athlete_id", "99"), ("game_id", "99"), ("espn_team_id", "99"),
        ("starter", False), ("ejected", True),
    ])
    def test_a_changed_observation_changes_the_hash(self, field, value):
        assert self._h(**{field: value}) != self._h()

    @pytest.mark.parametrize("field", ["starter", "ejected"])
    def test_unknown_is_distinct_from_false(self, field):
        """None means the provider said nothing; False means it said no."""
        assert self._h(**{field: None}) != self._h(**{field: False})

    def test_every_persisted_column_is_in_the_hash(self):
        """A column written from this observation but absent from the hash
        is one a correction could change while the row compared equal."""
        line = parse_box_score(synthetic()).lines[0]
        persisted = {"did_not_play", "dnp_reason", "starter", "ejected",
                     "minutes", "pts", "reb", "ast"}
        baseline = line.source_hash
        alternatives = {
            "did_not_play": True, "dnp_reason": "INJURY", "starter": False,
            "ejected": True, "minutes": 1.0, "pts": 1.0, "reb": 1.0, "ast": 1.0,
        }
        for column in persisted:
            changed = observation_hash(
                game_id=line.game_id, provider=line.provider,
                athlete_id=line.athlete_id, espn_team_id=line.espn_team_id,
                **{**{c: getattr(line, c) for c in persisted},
                   column: alternatives[column]},
            )
            assert changed != baseline, f"{column} is not covered by the hash"

    def test_null_and_zero_hash_differently(self):
        assert self._h(pts=None) != self._h(pts=0.0)

    def test_version_is_part_of_the_hash(self):
        assert self._h() != observation_hash(
            game_id="1", provider="espn", athlete_id="2", espn_team_id="3",
            did_not_play=False, dnp_reason=None, starter=True, ejected=False,
            minutes=30.0, pts=10.0, reb=5.0, ast=2.0,
            hash_version=HASH_VERSION + 1)

    def test_fetch_time_is_not_in_the_hash(self):
        """Re-fetching an unchanged game must not look like a correction."""
        first = parse_box_score(synthetic()).lines[0].source_hash
        second = parse_box_score(synthetic()).lines[0].source_hash
        assert first == second

    def test_profile_changes_do_not_look_like_corrections(self):
        base = parse_box_score(synthetic()).lines[0].source_hash
        renamed = parse_box_score(synthetic(athlete_over={
            "athlete": {"id": "1001", "guid": "g-1001", "displayName": "Renamed Player",
                        "shortName": "R. Player", "jersey": "99"}}))
        assert renamed.lines[0].source_hash == base

    def test_real_fixture_hashes_are_unique_per_player(self):
        box = parsed(FINAL)
        assert len({l.source_hash for l in box.lines}) == len(box.lines)


class TestNoFabricatedTimestamps:
    def test_the_record_carries_no_fetch_or_observation_time(self):
        """Those belong to the ingester; a parser inventing them would be
        asserting a freshness it cannot know."""
        line = parse_box_score(synthetic()).lines[0]
        assert not hasattr(line, "observed_at")
        assert not hasattr(line, "fetched_at")
        assert not hasattr(line, "source_as_of")

    def test_event_date_comes_from_the_payload(self):
        assert parse_box_score(synthetic()).date_utc.startswith("2026-10-27T02:00")

    def test_completion_is_never_inferred_from_the_clock(self):
        """A long-past tipoff that ESPN has not marked complete stays open."""
        box = parse_box_score(synthetic(
            header__competitions__0__status__type__completed=False,
            header__competitions__0__status__type__state="in",
            header__competitions__0__date="2003-10-29T00:00Z"))
        assert box.is_final is False
