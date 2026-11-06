"""The MVP watchlist publisher. An in-memory warehouse shape; no network."""

from __future__ import annotations

import json
import sqlite3
import subprocess

import pytest

from backend.scripts import build_mvp_watchlist as script
from backend.scripts.build_mvp_watchlist import PublicationRefused, build, load_ranking, publish, validate

SEASON = 2027
TEAMS = {str(i): f"T{i}" for i in range(1, 7)}


def roster(players):
    return {"retrieved_at": "2026-11-06T00:00:00Z", "players": {
        a: {"athlete_id": a, "name": f"P{a}", "team_espn_id": t, "team_abbreviation": f"T{t}"} for a, t in players.items()}}


RANKED = ["5", "3", "1", "2", "4"]
RANKING = {
    "season": SEASON, "publisher": "ESPN", "title": "t", "url": "https://www.espn.com/x", "published_on": "2026-08-26",
    "points_label": "ESPN expert panel points",
    "candidates": [{"rank": i + 1, "athlete_id": a, "name": f"P{a}", "expert_points": 100 - i} for i, a in enumerate(RANKED)],
}
FIVE = {"1": "1", "2": "2", "3": "3", "4": "4", "5": "5"}


def make(c, players=FIVE, retracted=frozenset()):
    return build(c, roster(players), RANKING, SEASON, retracted)


def by_id(payload, athlete):
    return next(x for x in payload["contenders"] if x["athlete_id"] == athlete)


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


def test_order_is_the_experts_even_when_statistics_disagree(conn):
    game(conn, "g001", "1", "2")
    for a, t, pts in (("1", "1", 60.0), ("2", "2", 50.0)):
        line(conn, a, "g001", pts=pts)
    p = make(conn)
    assert [x["athlete_id"] for x in p["contenders"]] == RANKED
    assert [x["expert_points"] for x in p["contenders"]] == [100, 99, 98, 97, 96]
    assert "score" not in p["contenders"][0]


def test_averages_record_and_cutoff(conn):
    game(conn, "g001", "1", "2")
    game(conn, "g002", "2", "1", hs=100, aw=90)
    line(conn, "1", "g001", pts=10.0, reb=4.0, ast=1.0)
    line(conn, "1", "g002", pts=21.0, reb=5.0, ast=2.0)
    c = by_id(make(conn), "1")
    assert (c["games_played"], c["pts"], c["reb"], c["ast"]) == (2, 15.5, 4.5, 1.5)
    assert (c["team_wins"], c["team_losses"]) == (1, 1)
    assert c["last_game"] == "2026-11-03T00:00:00Z"


def test_averages_round_half_up_like_espn():
    assert script.one_decimal(34 / 8) == 4.3


def test_no_qualifying_games_keeps_the_candidate_with_nulls_not_zeros(conn):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001", dnp=1, minutes=None, pts=None, reb=None, ast=None)
    line(conn, "2", "g001")
    p = make(conn)
    validate(p, RANKING)
    c = by_id(p, "1")
    assert [x["athlete_id"] for x in p["contenders"]] == RANKED
    assert (c["games_played"], c["pts"], c["reb"], c["ast"]) == (0, None, None, None)


def test_dnp_zero_minutes_and_missing_stats_are_not_appearances(conn):
    for i, kw in enumerate(({"dnp": 1}, {"minutes": 0.0}, {"pts": None}, {})):
        game(conn, f"g0{i:02d}", "1", "2")
        line(conn, "1", f"g0{i:02d}", **kw)
    assert by_id(make(conn), "1")["games_played"] == 1


def test_other_seasons_and_preseason_are_isolated(conn):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001", pts=20.0)
    game(conn, "g002", "1", "2", season=SEASON - 1)
    line(conn, "1", "g002", pts=99.0, season=SEASON - 1)
    game(conn, "g003", "1", "2", kind=1)
    line(conn, "1", "g003", pts=99.0, kind=1)
    c = by_id(make(conn), "1")
    assert (c["games_played"], c["pts"], c["team_wins"]) == (1, 20.0, 1)


def test_a_row_for_a_game_without_a_result_is_not_counted(conn):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001")
    game(conn, "g002", "1", "2", hs=None, aw=None)
    line(conn, "1", "g002", pts=99.0)
    assert by_id(make(conn), "1")["games_played"] == 1


def test_retraction_is_excluded(conn):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001")
    game(conn, "g002", "1", "2")
    line(conn, "1", "g002", pts=99.0)
    c = by_id(make(conn, retracted={("espn:1", "g002")}), "1")
    assert (c["games_played"], c["pts"]) == (1, 20.0)


def test_trade_keeps_the_season_and_uses_the_new_team(conn):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001")
    game(conn, "g002", "3", "4")
    line(conn, "1", "g002")
    c = by_id(make(conn, {**FIVE, "1": "3", "9": "1"}), "1")
    assert (c["games_played"], c["team_abbreviation"], c["team_wins"], c["team_losses"]) == (2, "T3", 1, 0)


def test_candidate_off_the_roster_stays_with_no_team(conn):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001")
    players = {k: v for k, v in FIVE.items() if k != "4"}
    c = by_id(make(conn, players), "4")
    assert (c["team_abbreviation"], c["team_wins"], c["games_played"]) == (None, None, 0)


def test_id_that_names_someone_else_refuses(conn):
    r = roster(FIVE)
    r["players"]["1"]["name"] = "Somebody Else"
    with pytest.raises(PublicationRefused):
        build(conn, r, RANKING, SEASON)


def test_game_without_rows_refuses(conn):
    game(conn, "g001", "1", "2")
    with pytest.raises(PublicationRefused):
        make(conn)


def test_ranking_for_another_season_refuses(tmp_path):
    path = tmp_path / "r.json"
    path.write_text(json.dumps(RANKING))
    assert load_ranking(path, SEASON)["season"] == SEASON
    with pytest.raises(PublicationRefused):
        load_ranking(path, SEASON + 1)


def test_ranking_source_and_statistics_source_stay_separate(conn):
    p = make(conn)
    assert p["ranking_source"]["published_on"] == "2026-08-26"
    assert p["ranking_source"]["url"].startswith("https://www.espn.com/")
    assert "warehouse" in p["statistics_source"] and p["statistics_source"] != p["ranking_source"]["publisher"]


def test_publish_skips_timestamp_only_and_refuses_fewer_games(conn, tmp_path):
    game(conn, "g001", "1", "2")
    line(conn, "1", "g001")
    out = tmp_path / "w.json"
    p = make(conn)
    assert publish(out, p)
    before = out.read_text()
    assert not publish(out, {**p, "generated_at": "x", "roster_retrieved_at": "y"})
    with pytest.raises(PublicationRefused):
        publish(out, {**p, "completed_games": 0, "as_of": None})
    assert out.read_text() == before


def test_validation_rejects_changed_candidates_and_any_image_url(conn):
    p = make(conn)
    swapped = {**p, "contenders": list(reversed(p["contenders"]))}
    with pytest.raises(PublicationRefused):
        validate(swapped, RANKING)
    with_image = json.loads(json.dumps(p))
    with_image["contenders"][0]["headshot_url"] = "x"
    with pytest.raises(PublicationRefused):
        validate(with_image)
    zeroed = json.loads(json.dumps(p))
    zeroed["contenders"][0]["pts"] = 0.0
    with pytest.raises(PublicationRefused):
        validate(zeroed)


def test_committed_ranking_is_espns_forecast():
    ranking = load_ranking(script.RANKING, SEASON)
    assert [(c["athlete_id"], c["name"], c["expert_points"]) for c in ranking["candidates"]] == [
        ("5104157", "Victor Wembanyama", 102), ("3112335", "Nikola Jokic", 31), ("3945274", "Luka Doncic", 28),
        ("4278073", "Shai Gilgeous-Alexander", 26), ("3032977", "Giannis Antetokounmpo", 8)]
    assert ranking["published_on"] == "2026-08-26" and "49643160" in ranking["url"]


def test_publisher_never_fetches_the_article():
    source = script.__file__
    text = open(source).read()
    assert "requests" not in text and "urllib" not in text and "espn.com" not in text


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
