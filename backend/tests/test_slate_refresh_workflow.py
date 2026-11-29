"""The 1:00 AM ET slate-refresh workflow: schedule, safety and idempotency wiring."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "slate_refresh.yml").read_text())
DAILY = yaml.safe_load((ROOT / ".github" / "workflows" / "daily_forecast.yml").read_text())
ON = WF.get("on", WF.get(True))
STEPS = WF["jobs"]["refresh"]["steps"]
run = lambda name: next(s for s in STEPS if s.get("name") == name)["run"]


def test_runs_off_the_hour_with_timezone_aware_crons():
    crons = [(c["cron"], c.get("timezone")) for c in ON["schedule"]]
    # Off the top of the hour, where GitHub's scheduler is least congested.
    assert [c for c, _ in crons] == ["7 1 * * *", "37 11 * * *", "37 16 * * *"]
    assert all(tz == "America/New_York" for _, tz in crons) and len(crons) == 3
    assert "workflow_dispatch" in ON  # manual recovery


def test_never_races_the_daily_forecast_push():
    assert WF["concurrency"] == DAILY["concurrency"] == {"group": "daily-forecast", "cancel-in-progress": False}


def test_one_commit_only_when_something_changed_and_only_courtgeek_artifacts():
    commit = run("Commit refreshed artifacts")
    assert "git diff --cached --quiet" in commit and commit.count("git push") == 1
    assert "player_props.json" in commit and "slate.json" in commit and "predictions" not in commit


def test_props_run_only_fills_missing_games_and_no_new_data_source():
    assert "--fill-missing" in run("Fill missing player props")
    scripts = " ".join(s.get("run", "") for s in STEPS)
    for module in ("publish_slate", "build_roster_index", "build_player_props"):
        assert f"backend.scripts.{module}" in scripts
    assert "research" not in scripts and "forecast_season" not in scripts


def test_failures_open_an_issue():
    assert any(s.get("if") == "failure()" and "gh issue" in s["run"] for s in STEPS)


def test_slate_mode_matches_the_one_am_schedule_exactly():
    # The mode is chosen by comparing the schedule string; a drifted cron would
    # silently turn the slate run into a props run.
    first = ON["schedule"][0]["cron"]
    assert f'"$SCHEDULE" = "{first}"' in run("Choose the step")


DAILY_ON = DAILY.get("on", DAILY.get(True))


def test_daily_forecast_has_a_guarded_fallback_in_the_shared_queue():
    crons = [(c["cron"], c.get("timezone")) for c in DAILY_ON["schedule"]]
    assert crons == [("30 4 * * *", "America/New_York"), ("7 6 * * *", "America/New_York")]
    assert DAILY["concurrency"] == {"group": "daily-forecast", "cancel-in-progress": False}
    gate, forecast = DAILY["jobs"]["gate"], DAILY["jobs"]["forecast"]
    assert forecast["needs"] == "gate" and forecast["if"] == "needs.gate.outputs.run == 'true'"
    check = next(s for s in gate["steps"] if s.get("id") == "check")["run"]
    # Only an automatic run may skip; a manual run is the recovery path and always proceeds.
    assert "daily_published" in check and "schedule|workflow_run" in check
    assert "published=true" in check and "early=true" in check
    # The gate makes no API call and no commit.
    assert "ODDS_API_KEY" not in str(gate) and "git push" not in str(gate)


def test_slate_refresh_finishing_starts_the_days_forecast():
    """The trigger that lands on time.

    GitHub delivers this repository's `schedule` events five to thirteen hours
    late, so both of the daily forecast's own crons routinely arrive in the
    afternoon and the warehouse sits a day stale until then. Slate Refresh runs
    three times a day in the same concurrency group, so its completion is a
    second chance to start the refresh -- no extra scheduled run, and the gate
    stops every trigger that has nothing to do.
    """
    trigger = DAILY_ON["workflow_run"]
    assert trigger["workflows"] == ["Slate Refresh"] and trigger["types"] == ["completed"]
    check = next(s for s in DAILY["jobs"]["gate"]["steps"] if s.get("id") == "check")["run"]
    # Slate Refresh's own 01:07 ET run must not drag an incomplete refresh along with it.
    assert "early=true" in check
    assert ON["schedule"][0]["cron"] == "7 1 * * *"
