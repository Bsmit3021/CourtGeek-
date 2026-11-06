"""The MVP watchlist publisher. An in-memory warehouse shape; no network."""

from __future__ import annotations

import json
import sqlite3
import subprocess

import pytest

from backend.scripts import build_mvp_watchlist as script
from backend.scripts.build_mvp_watchlist import PublicationRefused, build, publish, validate

SEASON = 2027
TEAMS = {str(i): f"T{i}" for i in range(1, 7)}


def roster(players):
    """Every fixture franchise is rostered, by a filler who never plays."""
    fillers = {f"90{t}": t for t in TEAMS}
    return {a: {"athlete_id": a, "name": f"P{a}", "team_espn_id": t, "team_abbreviation": TEAMS[t], "position": "G"} for a, t in {**fillers, **players}.items()}


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE teams(team_id INTEGER PRIMARY KEY, espn_id TEXT);
      CREATE TABLE games(game_id TEXT, season INT, season_type INT, date_utc TEXT, home_team_id INT, away_team_id INT, home_score INT, away_score INT);
      CREATE TABLE courtgeek_player_games(provider TEXT, athlete_id TEXT, game_id TEXT, season INT, season_type INT, did_not_play INT, minutes REAL, pts REAL, reb REAL, ast REAL);
    """)
    for t in TEAMS:
        c.execute("INSERT INTO teams VALUES (?, ?)", (int(t), t))
    return c


def game(c, gid, home, away, hs=100, aw=90, season=SEASON, kind=2):
    c.execute("INSERT INTO games VALUES (?,?,?,?,?,?,?,?)", (gid, season, kind, f"2026-11-{int(gid[-2:]) + 1:02d}T00:00:00Z", int(home), int(away), hs, aw))


def line(c, a, gid, pts=20.0, reb=5.0, ast=5.0, dnp=0, minutes=30.0, season=SEASON, kind=2):
    c.execute("INSERT INTO courtgeek_player_games VALUES ('espn',?,?,?,?,?,?,?,?,?)", (a, gid, season, kind, dnp, minutes, pts, reb, ast))


def slate(c, players, games=6):
    """Teams 1, 3, 5 beat 2, 4, 6. Every listed player plays every game."""
    for i in range(games):
        for j, (h, a) in enumerate((("1", "2"), ("3", "4"), ("5", "6"))):
            gid = f"g{j}{i:02d}"
            game(c, gid, h, a)
            for athlete, team in players.items():
                if team in (h, a):
                    line(c, athlete, gid, pts=20 + int(athlete))


FIVE = {"1": "1", "2": "2", "3": "3", "4": "4", "5": "5"}


def test_averages_rank_and_team_record(conn):
    slate(conn, FIVE)
    p = build(conn, roster(FIVE), SEASON)
    validate(p)
    assert p["status"] == "ok" and len(p["contenders"]) == 5
    assert p["contenders"][0]["athlete_id"] == "5"  # best line on a 6-0 team
    top = p["contenders"][0]
    assert (top["pts"], top["reb"], top["ast"], top["games_played"]) == (25.0, 5.0, 5.0, 6)
    assert (top["team_wins"], top["team_losses"]) == (6, 0)
    assert top["score"] == pytest.approx(35 * 1.25)
    assert "headshot_url" not in top
    assert top["name"] == "P5" and top["team_abbreviation"] == "T5"


def test_win_percentage_changes_order(conn):
    players = {"10": "2", "9": "1", "1": "3", "2": "5", "3": "3"}
    slate(conn, players)
    p = build(conn, roster(players), SEASON)
    assert p["contenders"][0]["athlete_id"] == "9"  # lower line, winning team


def test_dnp_and_zero_minutes_and_missing_stats_are_not_appearances(conn):
    slate(conn, FIVE)
    game(conn, "x99", "1", "3")
    line(conn, "1", "x99", pts=99, dnp=1, minutes=None)
    line(conn, "3", "x99", pts=99, minutes=0)
    p = build(conn, roster(FIVE), SEASON)
    one = next(c for c in p["contenders"] if c["athlete_id"] == "1")
    assert one["pts"] == 21.0 and one["games_played"] == 6
    conn.execute("UPDATE courtgeek_player_games SET pts = NULL WHERE athlete_id = '2' AND game_id = 'g000'")
    two = next(c for c in build(conn, roster(FIVE), SEASON)["contenders"] if c["athlete_id"] == "2")
    assert two["games_played"] == 5


def test_other_seasons_and_preseason_are_isolated(conn):
    slate(conn, FIVE)
    game(conn, "o01", "1", "2", season=2026)
    line(conn, "1", "o01", pts=99, season=2026)
    game(conn, "p01", "1", "2", kind=1)
    line(conn, "1", "p01", pts=99, kind=1)
    one = next(c for c in build(conn, roster(FIVE), SEASON)["contenders"] if c["athlete_id"] == "1")
    assert one["pts"] == 21.0 and one["games_played"] == 6


def test_one_big_night_is_not_eligible(conn):
    slate(conn, FIVE)
    line(conn, "6", "g000", pts=99)
    assert "6" not in [c["athlete_id"] for c in build(conn, roster({**FIVE, "6": "1"}), SEASON)["contenders"]]


def test_team_share_rule(conn):
    slate(conn, FIVE, games=10)
    for i in range(5):
        line(conn, "7", f"g00{i}" if i < 10 else "", pts=90)
    assert "7" not in [c["athlete_id"] for c in build(conn, roster({**FIVE, "7": "1"}), SEASON)["contenders"]]


def test_player_off_roster_is_excluded(conn):
    slate(conn, {**FIVE, "8": "1"})
    assert "8" not in [c["athlete_id"] for c in build(conn, roster(FIVE), SEASON)["contenders"]]


def test_a_row_for_a_game_without_a_result_is_not_counted(conn):
    slate(conn, FIVE)
    line(conn, "1", "unfinished", pts=99)
    one = next(c for c in build(conn, roster(FIVE), SEASON)["contenders"] if c["athlete_id"] == "1")
    assert one["pts"] == 21.0 and one["games_played"] == 6


def test_retraction_is_excluded(conn):
    slate(conn, FIVE)
    one = next(c for c in build(conn, roster(FIVE), SEASON, {("espn:1", "g000")})["contenders"] if c["athlete_id"] == "1")
    assert one["games_played"] == 5


def test_game_without_rows_refuses(conn):
    slate(conn, FIVE)
    game(conn, "z99", "1", "2")
    with pytest.raises(PublicationRefused):
        build(conn, roster(FIVE), SEASON)


def test_too_few_is_an_empty_honest_list(conn):
    slate(conn, FIVE, games=3)  # nobody has reached the minimum
    p = build(conn, roster(FIVE), SEASON)
    assert p["status"] == "insufficient_data" and p["contenders"] == []
    validate(p)


def test_publish_keeps_previous_on_insufficient_and_skips_timestamp_only(conn, tmp_path):
    out = tmp_path / "w.json"
    slate(conn, FIVE)
    good = build(conn, roster(FIVE), SEASON)
    assert publish(out, good) is True
    before = out.read_bytes()
    assert publish(out, {**good, "generated_at": "later"}) is False
    assert out.read_bytes() == before
    with pytest.raises(PublicationRefused):
        publish(out, {**good, "status": "insufficient_data", "contenders": []})
    assert out.read_bytes() == before
    assert publish(out, {**good, "season": 2028, "status": "insufficient_data", "contenders": []}) is True


def test_validation_rejects_duplicates_and_any_image_url(conn):
    slate(conn, FIVE)
    good = build(conn, roster(FIVE), SEASON)
    dup = json.loads(json.dumps(good))
    dup["contenders"][1]["athlete_id"] = dup["contenders"][0]["athlete_id"]
    with pytest.raises(PublicationRefused):
        validate(dup)
    image = json.loads(json.dumps(good))
    image["contenders"][0]["headshot_url"] = "https://a.espncdn.com/x.png"
    with pytest.raises(PublicationRefused):
        validate(image)


def _commit_step() -> str:
    text = (script.ROOT / ".github" / "workflows" / "daily_forecast.yml").read_text()
    start = text.index("- name: Commit the MVP watchlist")
    return text[start:text.index("- name: Report a refused MVP watchlist")]


def test_commit_step_can_only_touch_its_own_file():
    block = _commit_step()
    path = "backend/data/courtgeek/mvp_watchlist.json"
    assert [l.strip() for l in block.splitlines() if l.strip().startswith("git add")] == [f"git add {path}"]
    assert f"git diff --cached --quiet -- {path}" in block
    assert f'[automated]" -- {path}' in block


def test_commit_leaves_other_staged_files_out(tmp_path):
    path = "backend/data/courtgeek/mvp_watchlist.json"
    run = lambda *a: subprocess.run(a, cwd=tmp_path, check=True, capture_output=True, text=True).stdout
    run("git", "init", "-q")
    run("git", "config", "user.email", "t@example.invalid")
    run("git", "config", "user.name", "t")
    (tmp_path / path).parent.mkdir(parents=True)
    (tmp_path / path).write_text("1")
    (tmp_path / "other.json").write_text("1")
    run("git", "add", ".")
    run("git", "commit", "-qm", "start")
    (tmp_path / "other.json").write_text("timestamp")
    run("git", "add", "other.json")
    (tmp_path / path).write_text("2")
    run("git", "add", path)
    run("git", "commit", "-qm", "x", "--", path)
    assert run("git", "show", "--name-only", "--format=", "HEAD").split() == [path]
    assert "other.json" in run("git", "diff", "--cached", "--name-only")


def test_workflow_gates_the_commit_on_a_successful_publish():
    text = (script.ROOT / ".github" / "workflows" / "daily_forecast.yml").read_text()
    step = text.index("- name: Publish the MVP watchlist")
    assert text.index("- name: Commit the player-history artifact") < step < text.index("- name: Republish the warehouse")
    block = text[step:text.index("- name: Report a skipped player-history publication")]
    assert "steps.player_ingest.outcome == 'success'" in block
    assert "steps.mvp_watchlist.outcome == 'success'" in block
    assert "git add backend/data/courtgeek/mvp_watchlist.json" in block
    assert "steps.mvp_watchlist.outcome == 'failure'" in block


def test_committed_artifact_is_valid():
    validate(json.loads(script.OUT.read_text()))
