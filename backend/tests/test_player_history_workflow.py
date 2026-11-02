"""The daily job's CourtGeek steps: their wiring and their shell.

These assert the workflow FILE, because the properties that matter here are
properties of the job graph rather than of any script:

* A failed ingest must not publish. `continue-on-error` keeps the job green
  and leaves the warehouse holding yesterday's games; republishing from it
  would stamp a fresh `generated_at` on stale observations — an artifact
  that looks refreshed and is not.
* The forecast must be committed before any CourtGeek step can fail the job.
  The forecast, the live-record stamp and the injury observation cannot be
  backfilled; player history can, because resume is derived from the rows.
* A skipped CourtGeek publication must leave the Hardwood artifacts alone.

The deploy gate's shell is executed the way `test_warehouse_restore_workflow`
executes the restore shell: lifted out of the YAML and run under bash, so the
test covers the script that actually ships rather than a copy of it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/daily_forecast.yml"
BASH = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("bash")

INGEST = "Ingest last night's player box scores"
PUBLISH = "Publish the player-history artifact"
CONFIRM = "Confirm the player-history artifact is deployable"
COMMIT_PLAYERS = "Commit the player-history artifact"
COMMIT_FORECAST = "Commit refreshed artifacts"
REPORT_SKIP = "Report a skipped player-history publication"
REPUBLISH = "Republish the warehouse"
INTEGRITY = "Integrity check"

GATED = (PUBLISH, CONFIRM, COMMIT_PLAYERS)


@pytest.fixture(scope="module")
def steps():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["forecast"]["steps"]


@pytest.fixture(scope="module")
def order(steps):
    return [s.get("name") or s.get("uses") for s in steps]


def step(steps, name):
    return next(s for s in steps if s.get("name") == name)


class TestFailedIngestionDoesNotPublish:
    def test_the_ingest_is_identified_and_may_fail_without_ending_the_run(self, steps):
        ingest = step(steps, INGEST)
        assert ingest.get("continue-on-error") is True
        assert ingest.get("id") == "player_ingest", (
            "the gate below needs an id to read this step's outcome"
        )

    @pytest.mark.parametrize("name", GATED)
    def test_publication_is_gated_on_the_ingest(self, steps, name):
        assert step(steps, name)["if"] == "steps.player_ingest.outcome == 'success'"

    @pytest.mark.parametrize("name", GATED)
    def test_the_gate_reads_outcome_and_not_conclusion(self, steps, name):
        """`continue-on-error` rewrites `conclusion` to success and leaves
        `outcome` as the real result. A gate on `conclusion` would always
        pass and would publish exactly what this is meant to prevent."""
        assert "conclusion" not in step(steps, name)["if"]

    def test_a_skipped_publication_is_reported(self, steps):
        report = step(steps, REPORT_SKIP)
        assert report["if"] == "steps.player_ingest.outcome == 'failure'"
        assert "::warning::" in report["run"]
        assert "NOT republished" in report["run"]

    def test_the_publisher_itself_is_not_allowed_to_fail_quietly(self, steps):
        """A publisher that cannot write a valid artifact is a bug to see."""
        for name in GATED:
            assert not step(steps, name).get("continue-on-error", False)


class TestForecastFirstOrdering:
    def test_the_forecast_is_committed_before_any_courtgeek_step(self, order):
        committed = order.index(COMMIT_FORECAST)
        assert committed < order.index(INGEST)
        for name in (*GATED, REPORT_SKIP):
            assert committed < order.index(name)

    def test_the_unrecoverable_work_precedes_the_forecast_commit(self, order):
        """Each of these is permanently lost if the run does not reach it."""
        for name in ("Publish the forecast", "Score the live record",
                     "Record today's injury report"):
            assert order.index(name) < order.index(COMMIT_FORECAST)

    def test_the_forecast_commit_does_not_carry_the_courtgeek_artifact(self, steps):
        """Two commits, so a CourtGeek failure cannot strand the forecast."""
        assert "courtgeek" not in step(steps, COMMIT_FORECAST)["run"]
        assert "backend/data/courtgeek/" in step(steps, COMMIT_PLAYERS)["run"]

    def test_the_courtgeek_steps_run_after_the_integrity_check(self, order):
        """The publisher reads the same warehouse the gate passed on."""
        assert order.index(INTEGRITY) < order.index(INGEST)

    def test_the_warehouse_is_republished_whatever_courtgeek_did(self, steps, order):
        """A skipped publication must not strand the ingested rows: they are
        in the warehouse, and the asset is how the next run inherits them."""
        assert order.index(REPUBLISH) > order.index(REPORT_SKIP)
        assert "if" not in step(steps, REPUBLISH)


class TestSkippedPublicationPreservesHardwood:
    def test_only_the_courtgeek_directory_is_touched_by_the_gated_steps(self, steps):
        """A gated step must not write anywhere a Hardwood artifact lives."""
        hardwood = ("backend/data/predictions", "backend/data/diagnostics",
                    "backend/data/history")
        for name in GATED:
            run = step(steps, name)["run"]
            assert not [d for d in hardwood if d in run], (
                f"{name} reaches into a Hardwood artifact directory"
            )

    def test_the_gated_steps_run_no_forecast_code(self, steps):
        for name in GATED:
            run = step(steps, name)["run"]
            for script in ("forecast_season", "score_live", "title_race",
                           "build_history", "track_injuries", "build_warehouse"):
                assert script not in run, f"{name} runs {script}"

    def test_the_player_commit_stages_nothing_else(self, steps):
        run = step(steps, COMMIT_PLAYERS)["run"]
        added = [line for line in run.splitlines() if line.strip().startswith("git add")]
        assert added == ["git add backend/data/courtgeek/ || true"]


@pytest.mark.skipif(not BASH or not Path(BASH).exists(), reason="bash required")
class TestTheDeployGateShell:
    """The gate's own script, executed. It is the last thing between a
    broken artifact and a deploy that serves it."""

    def run_gate(self, tmp_path, steps, contents=None) -> subprocess.CompletedProcess:
        (tmp_path / "gate.sh").write_text(step(steps, CONFIRM)["run"], newline="\n")
        target = tmp_path / "backend/data/courtgeek/player_history.json"
        if contents is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(contents)
        # `setup-python` puts a bare `python` on PATH in the runner; this
        # machine may only have `python3`, so the shim stands in for it.
        (tmp_path / "bin").mkdir(exist_ok=True)
        shim = tmp_path / "bin/python"
        shim.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "$@"\n',
                        newline="\n")
        shim.chmod(0o755)
        return subprocess.run(
            [BASH, "-e", "-o", "pipefail", "-c",
             'export PATH="$PWD/bin:$PATH"; bash gate.sh'],
            cwd=tmp_path, capture_output=True, text=True, check=False,
        )

    def _valid(self) -> str:
        return json.dumps({
            "generated_at": "2026-11-01T11:00:00+00:00", "schema_version": 6,
            "basis": "observed", "window_max": 10, "athletes": 1, "observations": 2,
            "players": {"espn:900000001": {"observations": []}},
        })

    def test_a_valid_artifact_passes_and_reports_what_will_deploy(
        self, tmp_path, steps
    ):
        result = self.run_gate(tmp_path, steps, self._valid())
        assert result.returncode == 0, result.stderr
        assert "1 athletes, 2 observations, schema v6" in result.stdout

    def test_a_missing_artifact_fails_the_run(self, tmp_path, steps):
        result = self.run_gate(tmp_path, steps)
        assert result.returncode != 0
        assert "::error::" in result.stdout and "is missing" in result.stdout

    def test_unparseable_json_fails_the_run(self, tmp_path, steps):
        result = self.run_gate(tmp_path, steps, "{truncated")
        assert result.returncode != 0
        assert "not valid JSON" in result.stdout

    def test_an_artifact_with_no_observations_fails_the_run(self, tmp_path, steps):
        result = self.run_gate(tmp_path, steps, json.dumps(
            {"basis": "observed", "players": {}, "athletes": 0, "observations": 0}))
        assert result.returncode != 0
        assert "carries no observations" in result.stdout

    def test_a_forecast_artifact_is_not_mistaken_for_observations(
        self, tmp_path, steps
    ):
        """`basis` is the field that separates observed from predicted."""
        result = self.run_gate(tmp_path, steps, json.dumps(
            {"basis": "backtest", "players": {"espn:1": {}}}))
        assert result.returncode != 0
