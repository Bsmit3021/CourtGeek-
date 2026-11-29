"""The daily-publication guard behind the fallback and event-driven runs."""

import json
from datetime import datetime, timezone

from backend.scripts.daily_published import early, main, published


def _write(path, stamp):
    path.write_text(json.dumps({"generated_at": stamp}))
    return path


def _files(tmp_path, forecast, history):
    return (_write(tmp_path / "f.json", forecast), _write(tmp_path / "h.json", history))


NOW = datetime(2026, 11, 11, 11, 7, tzinfo=timezone.utc)  # 06:07 EST


def test_both_published_this_morning_skips(tmp_path):
    assert published(NOW, _files(tmp_path, "2026-11-11T09:35:00+00:00", "2026-11-11T09:36:00Z"))


def test_yesterdays_publication_runs(tmp_path):
    assert not published(NOW, _files(tmp_path, "2026-11-10T17:16:51+00:00", "2026-11-10T17:17:49+00:00"))


def test_forecast_done_but_player_stats_missing_runs(tmp_path):
    assert not published(NOW, _files(tmp_path, "2026-11-11T09:35:00Z", "2026-11-10T17:17:49Z"))


def test_missing_or_broken_artifact_runs(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    assert not published(NOW, (bad, tmp_path / "absent.json"))


def test_a_post_midnight_pre_four_am_publication_is_not_todays_daily_run(tmp_path):
    # 00:30 ET on the same date is a late manual run of yesterday's job.
    assert not published(NOW, _files(tmp_path, "2026-11-11T05:30:00Z", "2026-11-11T05:30:00Z"))


def test_eastern_date_across_dst(tmp_path):
    # Summer: 08:40 UTC is 04:40 EDT the same day; 07:40 UTC is 03:40 EDT, too early.
    now = datetime(2026, 7, 1, 10, 7, tzinfo=timezone.utc)
    assert published(now, _files(tmp_path, "2026-07-01T08:40:00Z", "2026-07-01T08:40:00Z"))
    assert not published(now, _files(tmp_path, "2026-07-01T07:40:00Z", "2026-07-01T08:40:00Z"))


def test_before_four_am_eastern_is_early():
    # Slate Refresh's own 01:07 ET run must not start the daily refresh: last
    # night's games, overtime included, have not all finished.
    assert early(datetime(2026, 11, 11, 6, 7, tzinfo=timezone.utc))        # 01:07 EST
    assert not early(datetime(2026, 11, 11, 9, 30, tzinfo=timezone.utc))   # 04:30 EST
    assert not early(datetime(2026, 11, 11, 21, 0, tzinfo=timezone.utc))   # 16:00 EST


def test_early_follows_eastern_across_dst():
    assert early(datetime(2026, 7, 1, 7, 40, tzinfo=timezone.utc))         # 03:40 EDT
    assert not early(datetime(2026, 7, 1, 8, 40, tzinfo=timezone.utc))     # 04:40 EDT


def test_both_flags_are_printed_for_the_gate(capsys):
    main(["--now", "2026-11-11T06:07:00+00:00"])
    assert capsys.readouterr().out.splitlines() == ["published=false", "early=true"]
