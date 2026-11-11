"""Slate-day publication: the 1:00 AM ET switch, DST nights, idempotency."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from backend.scripts import publish_slate as script
from backend.scripts.publish_slate import nba_day, slate

UTC = timezone.utc


@pytest.mark.parametrize("moment, expected", [
    ("2026-11-12T05:59:00Z", "2026-11-11"),  # 00:59 EST: still last night's slate
    ("2026-11-12T06:00:00Z", "2026-11-12"),  # 01:00 EST: the new day
    ("2026-11-12T04:30:00Z", "2026-11-11"),  # 23:30 EST the evening before
    # Spring forward (2027-03-14): 01:00 EST exists, 02:00-02:59 does not.
    ("2027-03-14T05:59:00Z", "2027-03-13"),  # 00:59 EST
    ("2027-03-14T06:00:00Z", "2027-03-14"),  # 01:00 EST
    ("2027-03-14T07:00:00Z", "2027-03-14"),  # 03:00 EDT
    # Fall back (2026-11-01): 01:00 EDT, then 01:00 EST again.
    ("2026-11-01T04:59:00Z", "2026-10-31"),  # 00:59 EDT
    ("2026-11-01T05:00:00Z", "2026-11-01"),  # first 01:00 EDT
    ("2026-11-01T06:30:00Z", "2026-11-01"),  # repeated 01:30 EST stays on the new day
    # Summer (EDT) midnight edge.
    ("2027-04-12T04:59:00Z", "2027-04-11"),  # 00:59 EDT
    ("2027-04-12T05:00:00Z", "2027-04-12"),  # 01:00 EDT
])
def test_the_nba_day_switches_at_one_am_eastern_across_dst(moment, expected):
    assert nba_day(datetime.fromisoformat(moment.replace("Z", "+00:00"))) == expected


GAMES = [
    {"game_id": "a", "date_utc": "2026-11-12T00:30:00Z"},  # Nov 11, 7:30 PM ET
    {"game_id": "b", "date_utc": "2026-11-12T03:00:00Z"},  # Nov 11, 10 PM ET
    {"game_id": "c", "date_utc": "2026-11-14T00:00:00Z"},  # Nov 13, 7 PM ET (Nov 12 has none)
]


def test_slate_is_the_current_day_then_the_next_game_day_on_a_day_without_games():
    late = slate(GAMES, datetime(2026, 11, 12, 5, 30, tzinfo=UTC))  # 00:30 EST
    assert late == {"schema_version": 1, "nba_day": "2026-11-11", "slate_day": "2026-11-11", "games_today": True, "game_ids": ["a", "b"]}
    idle = slate(GAMES, datetime(2026, 11, 12, 6, 0, tzinfo=UTC))  # 01:00 EST, no games Nov 12
    assert idle["nba_day"] == "2026-11-12" and idle["slate_day"] == "2026-11-13"
    assert idle["games_today"] is False and idle["game_ids"] == ["c"]
    assert slate(GAMES, datetime(2026, 11, 20, tzinfo=UTC))["slate_day"] is None


def test_writes_once_per_day_and_reruns_change_nothing(tmp_path):
    forecasts, out = tmp_path / "f.json", tmp_path / "slate.json"
    forecasts.write_text(json.dumps({"games": GAMES}))
    args = ["--forecasts", str(forecasts), "--out", str(out)]
    assert script.main(args + ["--now", "2026-11-12T05:30:00Z"]) == 0
    first = out.read_text()
    assert script.main(args + ["--now", "2026-11-12T05:45:00Z"]) == 0
    assert out.read_text() == first  # same NBA day, byte-identical: no commit, no deploy
    assert script.main(args + ["--now", "2026-11-12T06:05:00Z"]) == 0
    assert json.loads(out.read_text())["nba_day"] == "2026-11-12"


def test_check_flags_a_missed_or_delayed_switch_and_a_missing_forecast_changes_nothing(tmp_path):
    forecasts, out = tmp_path / "f.json", tmp_path / "slate.json"
    forecasts.write_text(json.dumps({"games": GAMES}))
    script.main(["--forecasts", str(forecasts), "--out", str(out), "--now", "2026-11-12T05:30:00Z"])
    assert script.main(["--out", str(out), "--check", "--now", "2026-11-12T05:50:00Z"]) == 0
    assert script.main(["--out", str(out), "--check", "--now", "2026-11-12T07:00:00Z"]) == 1  # 2 AM, still yesterday
    before = out.read_text()
    assert script.main(["--forecasts", str(tmp_path / "missing.json"), "--out", str(out), "--now", "2026-11-12T07:00:00Z"]) == 1
    assert out.read_text() == before
