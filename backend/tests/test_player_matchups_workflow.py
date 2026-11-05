"""The Daily Forecast opponent-matchup steps: wiring, and their real shell.

The validate and commit scripts are lifted out of the YAML and executed, so
these cover what ships. No production workflow, warehouse or remote is used.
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

from backend.scripts import build_player_matchups as publisher
from backend.services.data.warehouse import Warehouse
from backend.services.espn.client import current_season

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/daily_forecast.yml"
BASH = shutil.which("bash")
SEASON = current_season()

INGEST = "Ingest last night's player box scores"
HISTORY = "Publish the player-history artifact"
PUBLISH = "Publish the opponent-matchup artifacts"
VALIDATE = "Validate the opponent-matchup artifacts"
COMMIT = "Commit the player-history artifact"
REPUBLISH = "Republish the warehouse"
FAIL = "Fail the run if matchup publication failed"
ISSUE = "Open an issue if this run failed"


@pytest.fixture(scope="module")
def steps():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["forecast"]["steps"]


def step(steps, name):
    return next(s for s in steps if s.get("name") == name)


class TestWiring:
    def test_execution_order(self, steps):
        names = [s.get("name") for s in steps]
        chain = ["Commit refreshed artifacts", INGEST, HISTORY, PUBLISH, VALIDATE,
                 COMMIT, REPUBLISH, FAIL, ISSUE]
        positions = [names.index(n) for n in chain]
        assert positions == sorted(positions)

    def test_a_failed_ingest_prevents_publication(self, steps):
        assert step(steps, PUBLISH)["if"] == "steps.player_ingest.outcome == 'success'"
        assert step(steps, VALIDATE)["if"] == "steps.player_matchups.outcome == 'success'"
        assert step(steps, COMMIT)["if"] == "steps.player_ingest.outcome == 'success'"

    def test_publisher_is_the_named_module_with_no_bypass(self, steps):
        assert step(steps, PUBLISH)["run"].strip() == "python -m backend.scripts.build_player_matchups"
        assert "--allow-shrink" not in WORKFLOW.read_text()

    def test_staging_needs_a_validation_success(self, steps):
        assert step(steps, COMMIT)["env"]["MATCHUPS_VERIFIED"] == (
            "${{ steps.matchups_verified.outcome == 'success' }}")

    def test_failure_is_explicit_and_opens_the_issue(self, steps):
        fail = step(steps, FAIL)
        assert "steps.player_matchups.outcome == 'failure'" in fail["if"]
        assert "steps.matchups_verified.outcome == 'failure'" in fail["if"]
        assert "::error::" in fail["run"] and "exit 1" in fail["run"]
        assert step(steps, ISSUE)["if"] == "failure()"

    def test_failure_cannot_stop_the_history_commit_or_republish(self, steps):
        assert step(steps, PUBLISH)["continue-on-error"] is True
        assert step(steps, VALIDATE)["continue-on-error"] is True
        assert "if" not in step(steps, REPUBLISH)
        assert "--clobber" in step(steps, REPUBLISH)["run"]

    def test_existing_history_and_forecast_steps_remain(self, steps):
        assert step(steps, HISTORY)["run"].strip() == "python -m backend.scripts.build_player_history"
        assert not step(steps, HISTORY).get("continue-on-error")
        assert "courtgeek" not in step(steps, "Commit refreshed artifacts")["run"]

    def test_no_backfill_or_extra_pipeline_is_added(self, steps):
        assert sum("backfill_player_logs" in (s.get("run") or "") for s in steps) == 1


def shim(tmp: Path) -> dict:
    (tmp / "bin").mkdir(exist_ok=True)
    path = tmp / "bin/python"
    path.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "$@"\n')
    path.chmod(0o755)
    return {**os.environ, "PATH": f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}"}


def add_game(wh, gid, date, *, home=1, away=2, season=SEASON, played=True):
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO games (game_id, source, competition_id, season, season_type, "
            "date_utc, home_team_id, away_team_id, home_score, away_score, fetched_at) "
            "VALUES (?, 'espn', 'nba', ?, 2, ?, ?, ?, 100, 90, 'x')",
            (gid, season, date, home, away))
        if played:
            conn.execute(
                "INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, team_id, "
                "opponent_team_id, date_utc, season, season_type, did_not_play, minutes, pts, "
                "reb, ast, source, source_hash, observed_at, fetched_at, source_line_count) "
                "VALUES (?, 'espn', '900', ?, ?, ?, ?, 2, 0, 30.0, 10.0, 5.0, 3.0, "
                "'espn:summary', ?, 'x', 'x', 1)",
                (gid, home, away, date, season, f"h-{gid}"))


@pytest.mark.skipif(not BASH, reason="bash required")
class TestValidateShell:
    @pytest.fixture
    def site(self, tmp_path, steps):
        wh = Warehouse(tmp_path / "w.sqlite")
        wh.migrate()
        with wh.transaction() as conn:
            conn.execute("INSERT INTO competitions (competition_id, name, level) "
                         "VALUES ('nba', 'NBA', 'league')")
            for i in range(1, 31):
                conn.execute("INSERT INTO teams (team_id, espn_id, display_name, abbreviation) "
                             "VALUES (?, ?, ?, ?)", (i, str(i), f"Team {i}", f"T{i}"))
            conn.execute("INSERT INTO courtgeek_athletes (provider, athlete_id, display_name, "
                         "first_seen_utc, last_seen_utc) VALUES ('espn', '900', 'P', 'x', 'x')")
        add_game(wh, "g1", f"{SEASON - 1}-10-20")
        self.wh = wh
        self.out = tmp_path / "backend/data/courtgeek/player_matchups"
        manifest = tmp_path / "backend/data/coverage/player_game_gaps.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"unavailable_games": [], "identity_omissions": []}))
        self.manifest = manifest
        (tmp_path / "gate.sh").write_text(step(steps, VALIDATE)["run"])
        self.env = {**shim(tmp_path), "PYTHONPATH": str(REPO),
                    "HARDWOOD_WAREHOUSE": str(wh.path)}
        self.tmp = tmp_path
        assert self.publish() == 0
        return tmp_path

    def publish(self, season=SEASON):
        return publisher.main([
            "--warehouse", str(self.wh.path), "--out-dir", str(self.out),
            "--manifest", str(self.manifest), "--season", str(season)])

    def gate(self):
        return subprocess.run([BASH, "-e", "gate.sh"], cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)

    def test_valid_set_passes(self, site):
        result = self.gate()
        assert result.returncode == 0, result.stdout + result.stderr
        assert "30 files, 1 player-opponent pairs, verified" in result.stdout

    def test_missing_file_rejected(self, site):
        (self.out / "7.json").unlink()
        result = self.gate()
        assert result.returncode == 1 and "missing ['7.json']" in result.stdout

    def test_stray_temporary_file_rejected(self, site):
        (self.out / "7.json.123.tmp").write_text("{}")
        result = self.gate()
        assert result.returncode == 1 and "unexpected" in result.stdout

    def test_malformed_json_rejected(self, site):
        (self.out / "7.json").write_text("{not json")
        result = self.gate()
        assert result.returncode == 1 and "::error::" in result.stdout

    def test_wrong_schema_version_rejected(self, site):
        data = json.loads((self.out / "2.json").read_text())
        data["schema_version"] = 99
        (self.out / "2.json").write_text(json.dumps(data))
        assert self.gate().returncode == 1

    def test_invalid_observation_type_rejected(self, site):
        data = json.loads((self.out / "2.json").read_text())
        data["players"]["espn:900"]["observations"][0][6] = "10"
        (self.out / "2.json").write_text(json.dumps(data))
        assert self.gate().returncode == 1

    def test_artifacts_not_from_the_refreshed_warehouse_rejected(self, site):
        add_game(self.wh, "g2", f"{SEASON - 1}-10-25")
        result = self.gate()
        assert result.returncode == 1 and "does not match" in result.stdout

    def test_unexpected_coverage_gap_rejected_by_both(self, site):
        add_game(self.wh, "gap", f"{SEASON - 2}-03-01", season=SEASON - 1, played=False)
        before = (self.out / "2.json").read_bytes()
        assert self.publish() == 1
        assert (self.out / "2.json").read_bytes() == before
        result = self.gate()
        assert result.returncode == 1 and "no player" in result.stdout

    def test_unchanged_source_rewrites_nothing(self, site):
        before = {p.name: p.read_bytes() for p in self.out.iterdir()}
        assert self.publish() == 0
        assert {p.name: p.read_bytes() for p in self.out.iterdir()} == before

    def test_a_new_game_updates_only_the_relevant_files(self, site):
        before = {p.name: p.read_bytes() for p in self.out.iterdir()}
        add_game(self.wh, "g3", f"{SEASON - 1}-11-01", home=3, away=4)
        assert self.publish() == 0
        changed = {p.name for p in self.out.iterdir() if p.read_bytes() != before[p.name]}
        assert changed == {"3.json", "4.json"}
        assert self.gate().returncode == 0


@pytest.mark.skipif(not BASH, reason="bash required")
class TestCommitShell:
    HISTORY_FILE = "backend/data/courtgeek/player_history.json"
    MATCHUP = "backend/data/courtgeek/player_matchups/2.json"
    OTHER = "backend/data/predictions/game_forecasts.json"

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    @pytest.fixture
    def repo(self, tmp_path, steps):
        self.env = {**shim(tmp_path), "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1"}
        self.origin, work = tmp_path / "origin.git", tmp_path / "work"
        self.git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git(tmp_path, "clone", "-q", str(self.origin), str(work))
        self.git(work, "config", "user.email", "seed@example.invalid")
        self.git(work, "config", "user.name", "seed")
        for rel in (self.HISTORY_FILE, self.MATCHUP, self.OTHER):
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            self.write(work, rel)
        self.git(work, "add", ".")
        self.git(work, "commit", "-qm", "seed")
        self.git(work, "push", "-q", "origin", "HEAD:main")
        self.git(work, "branch", "-q", "--set-upstream-to=origin/main")
        (tmp_path / "commit.sh").write_text(step(steps, COMMIT)["run"])
        self.tmp = tmp_path
        return work

    def write(self, work, rel, value=1, stamp="old"):
        (work / rel).write_text(json.dumps({"generated_at": stamp, "value": value}))

    def run_step(self, work, verified):
        return subprocess.run(
            [BASH, "-e", str(self.tmp / "commit.sh")], cwd=work, capture_output=True,
            text=True, check=False, env={**self.env, "MATCHUPS_VERIFIED": verified})

    def pushed(self):
        return self.git(self.origin, "log", "--format=%s", "main").splitlines()

    def files(self):
        return self.git(self.origin, "show", "--name-only", "--format=", "main").splitlines()

    def test_success_publishes_both_in_one_commit(self, repo):
        self.write(repo, self.HISTORY_FILE, 2)
        self.write(repo, self.MATCHUP, 2)
        assert self.run_step(repo, "true").returncode == 0
        assert self.pushed() == ["chore: refresh player history [automated]", "seed"]
        assert sorted(self.files()) == sorted([self.HISTORY_FILE, self.MATCHUP])

    def test_a_matchup_only_change_is_committed(self, repo):
        self.write(repo, self.HISTORY_FILE, 1, stamp="new")
        self.write(repo, self.MATCHUP, 2)
        assert self.run_step(repo, "true").returncode == 0
        assert self.MATCHUP in self.files()

    def test_failed_validation_commits_no_matchup_but_keeps_history(self, repo):
        self.write(repo, self.HISTORY_FILE, 2)
        self.write(repo, self.MATCHUP, 2)
        assert self.run_step(repo, "false").returncode == 0
        assert self.files() == [self.HISTORY_FILE]

    def test_failed_validation_with_no_history_change_commits_nothing(self, repo):
        self.write(repo, self.MATCHUP, 2)
        assert self.run_step(repo, "false").returncode == 0
        assert self.pushed() == ["seed"]

    def test_timestamp_only_changes_make_no_commit(self, repo):
        self.write(repo, self.HISTORY_FILE, 1, stamp="new")
        self.write(repo, self.MATCHUP, 1, stamp="new")
        result = self.run_step(repo, "true")
        assert result.returncode == 0 and "unchanged" in result.stdout
        assert self.pushed() == ["seed"]

    def test_unrelated_files_are_not_staged(self, repo):
        self.write(repo, self.OTHER, 2)
        self.write(repo, self.MATCHUP, 2)
        assert self.run_step(repo, "true").returncode == 0
        assert self.files() == [self.MATCHUP]

    def test_a_rejected_push_fails_the_step(self, repo):
        hook = self.origin / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.write(repo, self.MATCHUP, 2)
        assert self.run_step(repo, "true").returncode != 0
        assert self.pushed() == ["seed"]
