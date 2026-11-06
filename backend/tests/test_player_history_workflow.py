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
        assert [line.strip() for line in added] == [
            "git add backend/data/courtgeek/player_history.json",
            "git add backend/data/courtgeek/player_matchups/",
        ]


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


@pytest.mark.skipif(not BASH or not Path(BASH).exists(), reason="bash required")
class TestTheCommitStepShell:
    """The commit step's own script, run against a throwaway repository with a
    local bare `origin`. The first production run published a 463-athlete
    artifact and this step printed "player history unchanged": the artifact
    is one minified line, and `git diff -I'"generated_at":'` ignored it."""

    ARTIFACT = "backend/data/courtgeek/player_history.json"
    FORECAST = "backend/data/predictions/game_forecasts.json"

    def payload(self, athletes=452, stamp="2026-10-28T19:07:25+00:00") -> str:
        # Minified exactly as `build_player_history._publish` writes it.
        return json.dumps({
            "generated_at": stamp, "schema_version": 6, "basis": "observed",
            "window_max": 10, "athletes": athletes, "observations": athletes * 3,
            "players": {f"espn:{n}": {"observations": []} for n in range(athletes)},
        }, separators=(",", ":"))

    def git(self, cwd, *args) -> str:
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    @pytest.fixture
    def repo(self, tmp_path, steps):
        # Isolated from the machine's own Git configuration in both directions.
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
        origin, work = tmp_path / "origin.git", tmp_path / "work"
        self.git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
        self.git(tmp_path, "clone", "-q", str(origin), str(work))
        self.git(work, "config", "user.email", "seed@example.invalid")
        self.git(work, "config", "user.name", "seed")
        for rel, text in ((self.ARTIFACT, self.payload()), (self.FORECAST, "{}\n")):
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text(text)
        self.git(work, "add", ".")
        self.git(work, "commit", "-qm", "seed")
        self.git(work, "push", "-q", "origin", "HEAD:main")
        self.git(work, "branch", "-q", "--set-upstream-to=origin/main")
        (tmp_path / "commit.sh").write_text(step(steps, COMMIT_PLAYERS)["run"], newline="\n")
        (tmp_path / "bin").mkdir()
        shim = tmp_path / "bin/python"
        shim.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "$@"\n', newline="\n")
        shim.chmod(0o755)
        self.origin, self.tmp = origin, tmp_path
        return work

    def run_step(self, work) -> subprocess.CompletedProcess:
        # `bash -e` is what the runner uses for a `run:` block.
        return subprocess.run(
            [BASH, "-e", str(self.tmp / "commit.sh")], cwd=work, capture_output=True,
            text=True, check=False,
            env={**self.env, "PATH": f"{self.tmp / 'bin'}{os.pathsep}{self.env['PATH']}"},
        )

    def published(self) -> list:
        return self.git(self.origin, "log", "--format=%s", "main").splitlines()

    def test_a_changed_one_line_artifact_is_committed_and_pushed(self, repo):
        (repo / self.ARTIFACT).write_text(
            self.payload(athletes=463, stamp="2026-11-02T11:00:00+00:00"))
        result = self.run_step(repo)
        assert result.returncode == 0, result.stderr
        assert "unchanged" not in result.stdout
        assert self.published()[0] == "chore: refresh player history [automated]"
        pushed = self.git(self.origin, "show", f"main:{self.ARTIFACT}")
        assert json.loads(pushed)["athletes"] == 463

    def test_a_first_publication_is_a_change(self, repo):
        self.git(repo, "rm", "-q", "--cached", self.ARTIFACT)
        self.git(repo, "commit", "-qm", "drop")
        self.git(repo, "push", "-q", "origin", "HEAD:main")
        result = self.run_step(repo)
        assert result.returncode == 0, result.stderr
        assert self.published()[0] == "chore: refresh player history [automated]"

    def test_a_timestamp_only_change_makes_no_commit(self, repo):
        (repo / self.ARTIFACT).write_text(self.payload(stamp="2026-11-02T11:00:00+00:00"))
        result = self.run_step(repo)
        assert result.returncode == 0, result.stderr
        assert "player history unchanged" in result.stdout
        assert self.published() == ["seed"]

    def test_an_identical_artifact_makes_no_commit(self, repo):
        result = self.run_step(repo)
        assert result.returncode == 0, result.stderr
        assert "player history unchanged" in result.stdout
        assert self.published() == ["seed"]

    def test_hardwood_artifacts_are_not_carried_by_this_commit(self, repo):
        (repo / self.FORECAST).write_text('{"changed": true}\n')
        (repo / self.ARTIFACT).write_text(self.payload(athletes=463))
        result = self.run_step(repo)
        assert result.returncode == 0, result.stderr
        files = self.git(self.origin, "show", "--name-only", "--format=", "main")
        assert files.splitlines() == [self.ARTIFACT]
        assert self.git(self.origin, "show", f"main:{self.FORECAST}") == "{}"

    def test_a_rejected_push_fails_the_step(self, repo):
        hook = self.origin / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\necho rejected >&2\nexit 1\n", newline="\n")
        hook.chmod(0o755)
        (repo / self.ARTIFACT).write_text(self.payload(athletes=463))
        result = self.run_step(repo)
        assert result.returncode != 0
        assert "unchanged" not in result.stdout
        assert self.published() == ["seed"]

    def test_a_failed_add_fails_the_step_rather_than_reading_as_unchanged(self, repo):
        """A missing directory used to be swallowed by `|| true`, leave
        nothing staged, and be reported as "player history unchanged"."""
        self.git(repo, "rm", "-rq", "backend/data/courtgeek")
        self.git(repo, "commit", "-qm", "drop")
        result = self.run_step(repo)
        assert result.returncode != 0
        assert "unchanged" not in result.stdout


class TestScheduledRunIsSelfContained:
    """The cron was disabled while the warehouse asset lived only upstream.

    It is enabled on the condition that restore and republish both address
    THIS repository's `warehouse-latest` release. A `--repo`/`-R` flag or an
    upstream name in either step would bring back the dependency that kept
    the schedule off, and a scheduled run would fail at restore every day.
    """

    @pytest.fixture(scope="class")
    def triggers(self):
        document = yaml.safe_load(WORKFLOW.read_text())
        # PyYAML reads the bare key `on` as the boolean True.
        return document.get("on", document.get(True))

    def test_the_daily_schedule_is_enabled(self, triggers):
        assert {"cron": "30 4 * * *", "timezone": "America/New_York"} in triggers["schedule"]

    def test_manual_dispatch_is_still_available(self, triggers):
        assert "full_rebuild" in triggers["workflow_dispatch"]["inputs"]

    @pytest.mark.parametrize("name", ["Restore the warehouse", REPUBLISH])
    def test_the_warehouse_asset_is_this_repositorys_own(self, steps, name):
        script = step(steps, name)["run"]
        assert "warehouse-latest" in script
        for foreign in ("--repo", "-R ", "roni-altshuler", "nba_predictor"):
            assert foreign not in script, f"{name} must not address another repository"
