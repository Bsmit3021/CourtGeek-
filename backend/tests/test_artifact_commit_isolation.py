"""The roster and MVP commit steps, executed.

Each test runs the step's real shell from the workflow in a temporary Git repo
with a bare `origin`, so the check, the commit and the push are all exercised.
The forecast commit step can leave timestamp-only files staged when it decides
nothing changed; these steps must not carry them.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
STEPS = {s.get("name"): s for s in yaml.safe_load((ROOT / ".github/workflows/daily_forecast.yml").read_text())["jobs"]["forecast"]["steps"]}
CASES = [
    ("Commit the roster index", "backend/data/courtgeek/roster_index.json", "chore: refresh roster index [automated]"),
    ("Commit the MVP watchlist", "backend/data/courtgeek/mvp_watchlist.json", "chore: refresh MVP watchlist [automated]"),
]
LEFTOVER = "backend/data/predictions/season_projections.json"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, env=ENV, check=True, capture_output=True, text=True).stdout


@pytest.fixture()
def repo(tmp_path):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], env=ENV, check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], env=ENV, check=True, capture_output=True)
    git(work, "checkout", "-q", "-B", "main")
    git(work, "config", "user.email", "start@example.invalid")
    git(work, "config", "user.name", "start")
    for _, path, _ in CASES:
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text("v1\n")
    (work / LEFTOVER).parent.mkdir(parents=True)
    (work / LEFTOVER).write_text("v1\n")
    git(work, "add", ".")
    git(work, "commit", "-qm", "start")
    git(work, "push", "-q", "-u", "origin", "main")
    return work


def run_step(repo, name):
    return subprocess.run(["bash", "-e", "-c", STEPS[name]["run"]], cwd=repo, env=ENV, capture_output=True, text=True)


def commits(repo):
    return int(git(repo, "rev-list", "--count", "HEAD"))


def stage_leftover(repo):
    (repo / LEFTOVER).write_text("timestamp only\n")
    git(repo, "add", LEFTOVER)


@pytest.mark.parametrize("name,path,message", CASES)
def test_a_changed_artifact_makes_one_commit_of_only_itself(repo, name, path, message):
    stage_leftover(repo)
    (repo / path).write_text("v2\n")
    before = commits(repo)
    result = run_step(repo, name)
    assert result.returncode == 0, result.stderr
    assert commits(repo) == before + 1
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == [path]
    assert git(repo, "log", "-1", "--format=%s").strip() == message
    assert git(repo, "rev-parse", "HEAD") == git(repo, "rev-parse", "origin/main")
    assert git(repo, "show", f"HEAD:{LEFTOVER}") == "v1\n"


@pytest.mark.parametrize("name,path,message", CASES)
def test_an_unchanged_artifact_makes_no_commit_even_with_a_leftover_staged(repo, name, path, message):
    stage_leftover(repo)
    before = commits(repo)
    result = run_step(repo, name)
    assert result.returncode == 0, result.stderr
    assert commits(repo) == before
    assert "unchanged" in result.stdout
    assert LEFTOVER in git(repo, "diff", "--cached", "--name-only")


@pytest.mark.parametrize("name,path,message", CASES)
def test_the_step_is_gated_and_cannot_stop_the_run(name, path, message):
    step = STEPS[name]
    assert step["continue-on-error"] is True
    assert "outcome == 'success'" in step["if"]
    assert [l.strip() for l in step["run"].splitlines() if l.strip().startswith("git add")] == [f"git add {path}"]
    assert f"--quiet -- {path}" in step["run"] and f'[automated]" -- {path}' in step["run"]


def test_no_step_publishes_an_athlete_image_url():
    assert "headshot" not in (ROOT / "backend/data/courtgeek/mvp_watchlist.json").read_text()
    assert "espncdn" not in (ROOT / "backend/scripts/build_mvp_watchlist.py").read_text()
