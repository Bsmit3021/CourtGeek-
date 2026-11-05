"""The opponent-matchup publisher (FR-05 data, WP-B.1).

Synthetic fixtures. Four franchises (ESPN ids 1-4) and one non-franchise
All-Star team; seasons 2025-2027 with 2027 current.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.scripts import build_player_matchups as script
from backend.scripts.build_player_matchups import (
    PublicationRefused,
    build,
    observation_dicts,
    publish,
)
from backend.services.data.warehouse import Warehouse

FRANCHISES = ("1", "2", "3", "4")
A, B = "900000001", "900000002"
EMPTY_MANIFEST = {"unavailable_games": [], "identity_omissions": []}


@pytest.fixture()
def wh(tmp_path) -> Warehouse:
    wh = Warehouse(tmp_path / "test.sqlite")
    wh.migrate()
    with wh.transaction() as conn:
        conn.execute("INSERT INTO competitions (competition_id, name, level) "
                     "VALUES ('nba', 'NBA', 'league')")
        for tid, abbr in ((1, "ONE"), (2, "TWO"), (3, "THR"), (4, "CHI"), (99, "STARS")):
            conn.execute("INSERT INTO teams (team_id, espn_id, display_name, abbreviation) "
                         "VALUES (?, ?, ?, ?)",
                         (tid, str(tid if tid != 99 else 132374), f"Team {abbr}", abbr))
        for aid, name in ((A, "Player A"), (B, "Player B")):
            conn.execute("INSERT INTO courtgeek_athletes (provider, athlete_id, display_name, "
                         "first_seen_utc, last_seen_utc) VALUES ('espn', ?, ?, 'x', 'x')",
                         (aid, name))
    return wh


_seq = [0]


def game(wh, date, *, home=1, away=2, season=2027, stype=2, gid=None) -> str:
    _seq[0] += 1
    gid = gid or f"g{_seq[0]:05d}"
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO games (game_id, source, competition_id, season, season_type, "
            "date_utc, home_team_id, away_team_id, home_score, away_score, fetched_at) "
            "VALUES (?, 'espn', 'nba', ?, ?, ?, ?, ?, 100, 90, 'x')",
            (gid, season, stype, date, home, away))
    return gid


def line(wh, gid, *, athlete=A, team=1, opp=2, dnp=False, minutes=30.0, pts=10.0,
         reb=5.0, ast=3.0):
    row = wh.conn.execute("SELECT date_utc, season, season_type FROM games WHERE game_id=?",
                          (gid,)).fetchone()
    with wh.transaction() as conn:
        conn.execute(
            "INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, team_id, "
            "opponent_team_id, date_utc, season, season_type, did_not_play, minutes, pts, "
            "reb, ast, source, source_hash, observed_at, fetched_at, source_line_count) "
            "VALUES (?, 'espn', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'espn:summary', ?, 'x', 'x', 2)",
            (gid, athlete, team, opp, row[0], row[1], row[2], int(dnp),
             None if dnp else minutes, None if dnp else pts, None if dnp else reb,
             None if dnp else ast, f"h-{gid}-{athlete}"))


def meeting(wh, date, *, athlete=A, team=1, opp=2, season=2027, stype=2, **stats) -> str:
    gid = game(wh, date, home=team, away=opp, season=season, stype=stype)
    line(wh, gid, athlete=athlete, team=team, opp=opp, **stats)
    return gid


def run(wh, manifest=EMPTY_MANIFEST, **kw):
    return build(wh, season=2027, manifest=manifest, generated_at="T",
                 first_season=2025, franchise_ids=FRANCHISES, **kw)


def entry(out, opp="2", athlete=A):
    return out[opp]["players"].get(f"espn:{athlete}")


def obs(out, opp="2", athlete=A):
    e = entry(out, opp, athlete)
    return observation_dicts(e) if e else []


# ------------------------------------------------------------- window sizes


def test_zero_meetings_is_absent_with_coverage_note(wh):
    meeting(wh, "2026-10-25", opp=3)
    out = run(wh)
    assert entry(out, "2") is None
    assert "not proof" in out["2"]["coverage"]["absence_means"]
    assert out["2"]["coverage"]["athlete_level_complete"] is False


@pytest.mark.parametrize("n", [1, 2, 3])
def test_one_two_three_meetings_are_not_padded(wh, n):
    for i in range(n):
        meeting(wh, f"2026-10-{10 + i}")
    out = run(wh)
    assert len(obs(out)) == n
    assert entry(out)["meetings"] == n


def test_more_than_three_keeps_newest_three(wh):
    ids = [meeting(wh, f"2026-10-{10 + i}", pts=float(i)) for i in range(5)]
    out = run(wh)
    assert [o["game_id"] for o in obs(out)] == ids[::-1][:3]
    assert entry(out)["meetings"] == 5


def test_multiple_seasons_and_season_types_contribute(wh):
    g25 = meeting(wh, "2025-03-01", season=2025)
    g26p = meeting(wh, "2026-05-01", season=2026, stype=3)
    g26pi = meeting(wh, "2026-04-15", season=2026, stype=5)
    out = run(wh)
    assert [o["game_id"] for o in obs(out)] == [g26p, g26pi, g25]
    assert [o["season"] for o in obs(out)] == [2026, 2026, 2025]
    assert out["2"]["seasons"] == [2025, 2026, 2027]


def test_date_order_descending_with_game_id_tiebreak(wh):
    g1 = game(wh, "2026-10-10", gid="401000001")
    g2 = game(wh, "2026-10-10", gid="401000002")
    g0 = game(wh, "2026-10-01", gid="401000009")
    for g in (g1, g2, g0):
        line(wh, g)
    assert [o["game_id"] for o in obs(run(wh))] == [g2, g1, g0]


# ------------------------------------------------------------------ identity


def test_trade_changes_team_not_athlete_key(wh):
    meeting(wh, "2025-03-01", season=2025, team=1, opp=2)
    meeting(wh, "2026-10-20", team=3, opp=2)
    out = run(wh)
    assert [o["team_espn_id"] for o in obs(out)] == ["3", "1"]
    assert list(out["2"]["players"]) == [f"espn:{A}"]


def test_opponent_identity_stable_and_file_per_franchise(wh):
    meeting(wh, "2026-10-20")
    out = run(wh)
    assert sorted(out) == ["1", "2", "3", "4"]
    assert out["2"]["opponent"] == {"espn_id": "2", "name": "Team TWO", "abbreviation": "TWO"}


def test_non_franchise_opponent_excluded(wh):
    meeting(wh, "2026-02-15", season=2026, team=1, opp=99)
    out = run(wh)
    assert "132374" not in out
    assert all(not p["players"] for p in out.values())


def test_players_do_not_leak_into_each_other(wh):
    meeting(wh, "2026-10-20", athlete=A, pts=30.0)
    meeting(wh, "2026-10-21", athlete=B, team=3, pts=7.0)
    out = run(wh)
    assert [o["pts"] for o in obs(out, athlete=A)] == [30.0]
    assert [o["pts"] for o in obs(out, athlete=B)] == [7.0]
    assert [o["team_espn_id"] for o in obs(out, athlete=B)] == ["3"]


# --------------------------------------------------------------- eligibility


def test_dnp_excluded(wh):
    meeting(wh, "2026-10-20", dnp=True)
    played = meeting(wh, "2026-10-10")
    out = run(wh)
    assert [o["game_id"] for o in obs(out)] == [played]
    assert entry(out)["meetings"] == 1


def test_unconfirmed_and_retracted_participation_excluded(wh, monkeypatch):
    # Unconfirmed lines are never stored by the ingest (`_classify` -> skip);
    # the one way such a line is in the table is a row stored before that
    # policy, which an audited retraction removes. Both are excluded here.
    gid = meeting(wh, "2026-10-20")
    kept = meeting(wh, "2026-10-10")
    monkeypatch.setattr(script, "retracted_observations",
                        lambda source: {(f"espn:{A}", gid)})
    out = run(wh)
    assert [o["game_id"] for o in obs(out)] == [kept]
    assert entry(out)["meetings"] == 1


def test_scheduled_game_line_excluded(wh):
    with wh.transaction() as conn:
        conn.execute("INSERT INTO scheduled_games (game_id, source, competition_id, season, "
                     "season_type, date_utc, home_team_id, away_team_id, fetched_at) "
                     "VALUES ('live1', 'espn', 'nba', 2027, 2, '2026-11-01', 1, 2, 'x')")
        conn.execute(
            "INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, team_id, "
            "opponent_team_id, date_utc, season, season_type, did_not_play, pts, source, "
            "source_hash, observed_at, fetched_at) VALUES ('live1', 'espn', ?, 1, 2, "
            "'2026-11-01', 2027, 2, 0, 4, 'espn', 'h', 'x', 'x')", (A,))
    assert entry(run(wh)) is None


def test_zero_stats_preserved(wh):
    meeting(wh, "2026-10-20", minutes=2.0, pts=0.0, reb=0.0, ast=0.0)
    o = obs(run(wh))[0]
    assert (o["minutes"], o["pts"], o["reb"], o["ast"]) == (2.0, 0.0, 0.0, 0.0)


def test_null_stats_stay_null(wh):
    meeting(wh, "2026-10-20", minutes=None, pts=12.0, reb=None, ast=1.0)
    o = obs(run(wh))[0]
    assert o["minutes"] is None and o["reb"] is None and o["pts"] == 12.0


# ------------------------------------------------------------------ coverage


def test_missing_playoff_game_reported_as_unavailable(wh):
    gid = game(wh, "2026-05-01", home=1, away=2, season=2026, stype=3, gid="401869402")
    manifest = {"unavailable_games": [{"game_id": gid, "reason": "espn_summary_unavailable"}],
                "identity_omissions": []}
    out = run(wh, manifest)
    for team in ("1", "2"):
        cov = out[team]["coverage"]
        assert [u["game_id"] for u in cov["unavailable_games"]] == [gid]
        assert cov["seasons"]["2026"]["season_types"]["3"] == {
            "completed_games": 1, "games_with_observations": 0}
    assert out["3"]["coverage"]["unavailable_games"] == []


def test_unexplained_historical_gap_refuses(wh):
    game(wh, "2026-05-01", season=2026, stype=3)
    with pytest.raises(PublicationRefused, match="no player"):
        run(wh)


def test_chicago_identity_omission_lands_in_the_other_teams_file(wh):
    gid = game(wh, "2025-11-23", home=4, away=2, season=2026)
    line(wh, gid, team=4, opp=2)
    manifest = {"unavailable_games": [], "identity_omissions": [
        {"game_id": gid, "team_espn_id": "4", "reason": "did_not_play"}]}
    out = run(wh, manifest)
    assert [o["game_id"] for o in out["2"]["coverage"]["identity_omissions"]] == [gid]
    assert out["4"]["coverage"]["identity_omissions"] == []
    assert out["2"]["coverage"]["seasons"]["2026"]["season_types"]["2"][
        "games_with_observations"] == 1


def test_current_season_partial_coverage(wh):
    meeting(wh, "2026-10-20")
    pending = game(wh, "2026-11-01")  # completed, not yet ingested
    out = run(wh)
    cov = out["2"]["coverage"]
    assert cov["seasons"]["2027"]["in_progress"] is True
    assert cov["seasons"]["2026"]["in_progress"] is False
    assert [p["game_id"] for p in cov["pending_games"]] == [pending]


# ---------------------------------------------------------------- publishing


def test_repeat_publication_is_semantically_equal_and_not_rewritten(wh, tmp_path):
    meeting(wh, "2026-10-20")
    out_dir = tmp_path / "m"
    assert publish(out_dir, run(wh), set())["written"] == 4
    before = {p.name: p.read_bytes() for p in out_dir.iterdir()}
    again = build(wh, season=2027, manifest=EMPTY_MANIFEST, generated_at="LATER",
                  first_season=2025, franchise_ids=FRANCHISES)
    result = publish(out_dir, again, set())
    assert result == {"written": 0, "unchanged": 4}
    assert {p.name: p.read_bytes() for p in out_dir.iterdir()} == before


def test_unexpected_removal_refuses_and_leaves_files(wh, tmp_path):
    gid = meeting(wh, "2026-10-20")
    meeting(wh, "2026-10-21", athlete=B)
    out_dir = tmp_path / "m"
    publish(out_dir, run(wh), set())
    before = (out_dir / "2.json").read_bytes()
    with wh.transaction() as conn:
        conn.execute("DELETE FROM courtgeek_player_games WHERE game_id=? AND athlete_id=?",
                     (gid, A))
    meeting(wh, "2026-10-22", athlete=B)  # something else changes too
    with pytest.raises(PublicationRefused, match="pair absent"):
        publish(out_dir, run(wh), set())
    assert (out_dir / "2.json").read_bytes() == before


def test_full_window_rotation_accepted(wh, tmp_path):
    ids = [meeting(wh, f"2026-10-{10 + i}") for i in range(3)]
    out_dir = tmp_path / "m"
    publish(out_dir, run(wh), set())
    newest = meeting(wh, "2026-10-20")
    assert publish(out_dir, run(wh), set())["written"] >= 1
    data = json.loads((out_dir / "2.json").read_text())
    assert [o["game_id"] for o in observation_dicts(data["players"][f"espn:{A}"])] == [
        newest, ids[2], ids[1]]
    assert data["players"][f"espn:{A}"]["meetings"] == 4


def test_existing_files_never_deleted(wh, tmp_path):
    meeting(wh, "2026-10-20")
    out_dir = tmp_path / "m"
    out_dir.mkdir()
    (out_dir / "77.json").write_text("{}")
    publish(out_dir, run(wh), set())
    assert (out_dir / "77.json").exists()


def test_malformed_payload_refused(wh, tmp_path):
    meeting(wh, "2026-10-20")
    out = run(wh)
    out["2"]["players"][f"espn:{A}"]["observations"][0].pop()
    with pytest.raises(PublicationRefused, match="malformed"):
        publish(tmp_path / "m", out, set())
    assert not (tmp_path / "m").exists()


def test_main_refuses_without_manifest(wh, tmp_path):
    assert script.main(["--warehouse", str(wh.path), "--out-dir", str(tmp_path / "m"),
                        "--manifest", str(tmp_path / "none.json"), "--season", "2027"]) == 1


def test_repository_manifest_is_well_formed():
    manifest = script.load_manifest()
    assert {g["game_id"] for g in manifest["unavailable_games"]} == {
        "401869402", "401871334", "401871337", "401873343"}
    assert len(manifest["identity_omissions"]) == 33
    assert {g["team_espn_id"] for g in manifest["identity_omissions"]} == {"4"}


def test_observation_source_is_the_warehouse_provenance(wh):
    meeting(wh, "2026-10-20")
    out = run(wh)
    assert out["2"]["observation_sources"] == ["espn:summary"]
    assert out["3"]["observation_sources"] == []


@pytest.mark.parametrize("key", ["unavailable_games", "identity_omissions"])
def test_manifest_game_not_in_warehouse_refuses(wh, key):
    manifest = {**EMPTY_MANIFEST,
                key: [{"game_id": "nope", "team_espn_id": "4", "reason": "x"}]}
    with pytest.raises(PublicationRefused, match="not in the warehouse"):
        run(wh, manifest)


def test_omission_for_team_not_in_game_refuses(wh):
    gid = meeting(wh, "2026-10-20")
    manifest = {**EMPTY_MANIFEST,
                "identity_omissions": [{"game_id": gid, "team_espn_id": "4", "reason": "x"}]}
    with pytest.raises(PublicationRefused, match="did not play"):
        run(wh, manifest)


def test_statistic_of_wrong_type_refused(wh, tmp_path):
    meeting(wh, "2026-10-20")
    out = run(wh)
    out["2"]["players"][f"espn:{A}"]["observations"][0][6] = "10"
    with pytest.raises(PublicationRefused, match="neither a number nor null"):
        publish(tmp_path / "m", out, set())
