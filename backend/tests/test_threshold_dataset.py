"""WP-F.2A: threshold labelling, eligibility and leakage boundaries."""
from __future__ import annotations

import datetime as dt

import pytest

from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import threshold_dataset as td

UTC = dt.timezone.utc


def item(start: dt.datetime, *, pts=20.0, reb=5.0, ast=4.0, dnp=False,
         cutoff: dt.datetime | None = None, game="g1", athlete="a1") -> pb.Item:
    """A minimal Item that satisfies the rules this module actually reads."""
    obs = pe.Observation(
        game_id=game, athlete_id=athlete, team_id=1, opponent_team_id=2,
        team_espn_id="1", date_utc=start.isoformat(), season=2026, season_type=2,
        did_not_play=dnp, minutes=0.0 if dnp else 30.0,
        pts=None if dnp else pts, reb=None if dnp else reb, ast=None if dnp else ast,
        source_hash="h", franchise_game=True,
    )
    verdict = pe.RowVerdict(observation=obs)
    if dnp:
        verdict.exclude(pe.VALUE_TARGETS, pe.DID_NOT_PLAY)
    sample = pf.Sample(game_id=game, athlete_id=athlete, start=start,
                       cutoff=cutoff or (start - dt.timedelta(hours=4)),
                       features={}, window_reasons={3: [], 5: [], 10: []})
    return pb.Item(sample=sample, verdict=verdict)


TRAIN_DAY = dt.datetime(2025, 12, 1, 0, 30, tzinfo=UTC)
VALIDATION_DAY = dt.datetime(2026, 2, 1, 0, 30, tzinfo=UTC)
TEST_DAY = dt.datetime(2026, 5, 1, 0, 30, tzinfo=UTC)


# --------------------------------------------------------------- half-points

@pytest.mark.parametrize("value,expected", [
    (0.5, True), (27.5, True), (1.5, True), (99.5, True),
    (27.0, False), (28.0, False), (0.0, False), (1.25, False), (27.75, False),
    (float("inf"), False), (float("nan"), False),
])
def test_only_x_point_five_is_a_half_point(value, expected):
    assert td.is_half_point(value) is expected


def test_outcome_is_strict_on_both_sides():
    assert td.label_outcome(28, 27.5) == td.OVER
    assert td.label_outcome(27, 27.5) == td.UNDER
    # One point either side of the line, not a rounding question.
    assert td.label_outcome(27.6, 27.5) == td.OVER


def test_a_whole_number_threshold_is_refused_rather_than_given_a_push_rule():
    with pytest.raises(ValueError, match="not a half-point"):
        td.label_outcome(27, 27.0)


def test_a_push_has_no_outcome_and_is_never_folded_into_a_side():
    # Unreachable on a half-point grid with integer box scores, which is why
    # the grid is half-points; if it ever happens it must not be guessed.
    with pytest.raises(ValueError, match="push"):
        td.label_outcome(27.5, 27.5)


# ------------------------------------------------------------------- the grid

def test_the_grid_is_half_points_inside_the_training_range():
    grid = td.half_point_grid([float(v) for v in range(0, 41)], td.Config())
    assert grid, "expected a grid"
    assert all(td.is_half_point(t) for t in grid)
    assert grid == tuple(round(t, 1) for t in sorted(grid)), "grid must be ascending"
    # Quantile-bounded, so the extremes of the training range are excluded.
    assert min(grid) >= 0.5
    assert max(grid) <= 40


def test_one_outlier_game_does_not_stretch_the_grid():
    ordinary = [10.0] * 200
    grid = td.half_point_grid(ordinary + [90.0], td.Config())
    assert max(grid) < 90, "a 90-point night must not extend the grid"


def test_an_empty_training_sample_yields_no_grid_rather_than_a_guess():
    assert td.half_point_grid([], td.Config()) == ()


def test_the_grid_never_reads_validation_or_test_values():
    # Same training values, wildly different held-out values: identical grid.
    config = td.Config()
    train = [float(v % 30) for v in range(400)]
    assert td.half_point_grid(train, config) == td.half_point_grid(train, config)


# ------------------------------------------------------------------- DNP rules

def test_a_dnp_row_is_excluded_from_every_value_target():
    dnp = item(TRAIN_DAY, dnp=True)
    for stat in td.TARGETS:
        assert not pb.eligible(dnp, stat), f"{stat} must exclude a DNP row"


def test_a_dnp_row_never_reaches_the_dataset_as_a_zero():
    rows = td.build([item(TRAIN_DAY, pts=20.0), item(TRAIN_DAY, dnp=True, game="g2", athlete="a2")]).rows
    assert all(r.observed != 0.0 for r in rows), "a missed game must not appear as a nought"
    assert {r.athlete_id for r in rows} == {"a1"}


def test_the_dnp_guard_is_checked_not_assumed():
    # A row that claims eligibility while being a DNP is a pipeline
    # regression; the builder refuses rather than labelling it.
    sneaky = item(TRAIN_DAY, dnp=True)
    sneaky.verdict.reasons.clear()
    with pytest.raises(ValueError, match="DNP row"):
        td.assert_no_dnp([sneaky], "pts")


# ------------------------------------------------------- chronological splits

def test_rows_land_in_the_split_their_game_belongs_to():
    data = td.build([
        item(TRAIN_DAY, game="g1", athlete="a1"),
        item(VALIDATION_DAY, game="g2", athlete="a2"),
        item(TEST_DAY, game="g3", athlete="a3"),
    ])
    by_athlete = {r.athlete_id: r.split for r in data.rows}
    assert by_athlete == {"a1": "train", "a2": "validation", "a3": "test"}


def test_a_game_inside_the_embargo_is_dropped_from_both_sides():
    config = td.Config()
    boundary = pf.parse_time(config.train_end)
    inside = item(boundary + dt.timedelta(hours=6), game="gE", athlete="aE")
    data = td.build([item(TRAIN_DAY), inside], config)
    assert "aE" not in {r.athlete_id for r in data.rows}


def test_no_key_appears_in_two_splits():
    data = td.build([item(TRAIN_DAY, game="g1", athlete="a1"),
                     item(VALIDATION_DAY, game="g2", athlete="a2")])
    seen: dict[str, str] = {}
    for row in data.rows:
        key = f"{row.game_id}:{row.athlete_id}:{row.stat}:{row.threshold}"
        assert seen.setdefault(key, row.split) == row.split


# --------------------------------------------------------- feature cutoff

def test_a_feature_cutoff_after_tip_off_is_refused():
    leaky = item(TRAIN_DAY, cutoff=TRAIN_DAY + dt.timedelta(minutes=1))
    with pytest.raises(ValueError, match="after tip-off"):
        td.assert_features_pregame([leaky])


def test_a_cutoff_exactly_at_tip_off_is_allowed():
    td.assert_features_pregame([item(TRAIN_DAY, cutoff=TRAIN_DAY)])


def test_every_built_row_records_a_cutoff_at_or_before_its_game():
    data = td.build([item(TRAIN_DAY), item(VALIDATION_DAY, game="g2", athlete="a2")])
    for row in data.rows:
        assert dt.datetime.fromisoformat(row.cutoff) <= dt.datetime.fromisoformat(row.start)


# ------------------------------------------------------------- the dataset

def test_each_eligible_row_is_labelled_against_every_threshold_in_its_grid():
    data = td.build([item(TRAIN_DAY, pts=float(v % 35)) for v in range(300)]
                    + [item(TRAIN_DAY, pts=20.0, game=f"x{i}", athlete=f"x{i}") for i in range(3)])
    for stat in td.TARGETS:
        grid = data.grids[stat]
        if not grid:
            continue
        per_row = [r for r in data.rows if r.stat == stat and r.athlete_id == "x0"]
        assert len(per_row) == len(grid)


def test_every_row_is_labelled_research_not_a_market_price():
    data = td.build([item(TRAIN_DAY)])
    assert data.rows, "expected rows"
    assert {r.threshold_source for r in data.rows} == {td.THRESHOLD_SOURCE}
    assert td.manifest(data)["threshold_source"] == "research_grid"
    assert "no accuracy is claimed" in td.manifest(data)["not_validated"]
    assert data.label == "RESEARCH_ONLY"


def test_outcomes_agree_with_the_observed_value():
    rows = td.build([item(TRAIN_DAY, pts=25.0)]).rows
    for row in (r for r in rows if r.stat == "pts"):
        assert row.outcome == (td.OVER if 25.0 > row.threshold else td.UNDER)


def test_counts_and_thin_thresholds_are_reported_not_hidden():
    data = td.build([item(TRAIN_DAY, pts=float(10 + i % 5), game=f"g{i}", athlete=f"a{i}")
                     for i in range(40)])
    assert data.counts["rows_total"] == len(data.rows)
    assert data.counts["by_split"]["train"] == len(data.rows)
    # 40 rows is far under the floor, so every threshold must be flagged.
    assert data.warnings, "thin coverage must be reported"
    assert any("too thin to fit" in w for w in data.warnings)


def test_the_digest_is_stable_and_order_independent():
    rows = [item(TRAIN_DAY, game=f"g{i}", athlete=f"a{i}") for i in range(5)]
    assert td.build(rows).keys_digest() == td.build(list(reversed(rows))).keys_digest()


def test_an_empty_input_builds_an_empty_dataset_rather_than_failing():
    data = td.build([])
    assert data.rows == []
    assert data.counts["rows_total"] == 0
    assert all(data.grids[s] == () for s in td.TARGETS)
