"""The roster-index publisher. Synthetic rosters; no network."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from backend.scripts import build_roster_index as script
from backend.scripts.build_roster_index import FRANCHISES, SnapshotRefused, build, main, publish, validate

SEASON = 2027
WHEN = datetime(2026, 11, 6, tzinfo=timezone.utc)


def roster(team_id, season=SEASON, count=12):
    return {
        "season": {"year": season},
        "team": {"id": team_id, "abbreviation": FRANCHISES[team_id]},
        "athletes": [{"id": str(int(team_id) * 1000 + i), "displayName": f"Player {team_id}-{i}",
                      "position": {"abbreviation": "G"}} for i in range(count)],
    }


def snapshot(**changes):
    def fetch(team_id):
        payload = roster(team_id)
        if team_id in changes:
            changes[team_id](payload)
        return payload
    return build(SEASON, fetch, spacing=0, now=WHEN)


def test_covers_thirty_franchises_with_unique_athletes_and_contract():
    payload = snapshot()
    validate(payload)
    assert {row[3] for row in payload["players"]} == set(FRANCHISES.values())
    assert payload["player_count"] == 360 == len({row[0] for row in payload["players"]})
    assert payload["season"] == SEASON
    assert payload["source"] == "espn:team-roster"
    assert payload["retrieved_at"] == "2026-11-06T00:00:00Z"
    assert dict(zip(payload["fields"], payload["players"][0])) == {
        "athlete_id": "1000", "name": "Player 1-0", "team_espn_id": "1",
        "team_abbreviation": "ATL", "position": "G"}


def test_missing_position_is_null_and_repeat_within_a_team_dedupes():
    def change(p):
        del p["athletes"][0]["position"]
        p["athletes"].append(dict(p["athletes"][1]))
    payload = snapshot(**{"1": change})
    assert payload["players"][0][4] is None
    assert sum(row[2] == "1" for row in payload["players"]) == 12


@pytest.mark.parametrize("change", [
    lambda p: p["team"].update(id="2"),
    lambda p: p["team"].update(abbreviation="XXX"),
    lambda p: p.update(season={"year": 2026}),
    lambda p: p.pop("season"),
    lambda p: p.update(athletes=None),
    lambda p: p.update(athletes=p["athletes"][:9]),
    lambda p: p["athletes"][0].update(id="abc"),
    lambda p: p["athletes"][0].update(displayName=" "),
])
def test_a_bad_roster_refuses_the_snapshot(change):
    with pytest.raises(SnapshotRefused):
        snapshot(**{"5": change})


def test_an_athlete_on_two_teams_is_refused():
    with pytest.raises(SnapshotRefused, match="on teams"):
        snapshot(**{"2": lambda p: p["athletes"][0].update(id="1000")})


def test_a_failed_team_retrieval_refuses_the_snapshot():
    def fetch(team_id):
        if team_id == "30":
            raise SnapshotRefused("down")
        return roster(team_id)
    with pytest.raises(SnapshotRefused):
        build(SEASON, fetch, spacing=0)


def test_failure_leaves_the_published_file_byte_identical(tmp_path, monkeypatch):
    out = tmp_path / "roster_index.json"
    publish(out, snapshot())
    before = out.read_bytes()
    def down(*_, **__):
        raise script.httpx.ConnectError("down")
    monkeypatch.setattr(script.httpx, "get", down)
    monkeypatch.setattr(script.time, "sleep", lambda _: None)
    monkeypatch.setattr(script, "current_season", lambda: SEASON)
    assert main(["--out", str(out)]) == 1
    assert out.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["roster_index.json"]


def test_a_failed_first_publish_writes_nothing(tmp_path):
    payload = snapshot()
    payload["player_count"] = 1
    with pytest.raises(SnapshotRefused):
        publish(tmp_path / "x.json", payload)
    assert not list(tmp_path.iterdir())


def test_timestamp_only_change_does_not_rewrite_but_a_move_does(tmp_path):
    out = tmp_path / "roster_index.json"
    assert publish(out, snapshot()) is True
    before = out.read_bytes()
    later = snapshot()
    later["retrieved_at"] = "2026-11-07T00:00:00Z"
    assert publish(out, later) is False
    assert out.read_bytes() == before

    def moved(p):
        p["athletes"][0]["displayName"] = "Someone New"
    changed = snapshot(**{"3": moved})
    changed["retrieved_at"] = "2026-11-07T00:00:00Z"
    assert publish(out, changed) is True
    assert json.loads(out.read_text())["retrieved_at"] == "2026-11-07T00:00:00Z"


def test_the_workflow_publishes_without_blocking_the_warehouse():
    text = (script.ROOT / ".github" / "workflows" / "daily_forecast.yml").read_text()
    step = text.index("- name: Publish the roster index")
    assert step > text.index("- name: Republish the warehouse")
    assert step < text.index("- name: Open an issue if this run failed")
    block = text[step:text.index("- name: Fail the run if matchup publication failed")]
    assert "continue-on-error: true" in block
    assert "git add backend/data/courtgeek/roster_index.json" in block
    assert "steps.roster_index.outcome == 'success'" in block
    assert "steps.roster_index.outcome == 'failure'" in block


def test_the_published_artifact_is_valid_for_a_current_contract():
    validate(json.loads(script.OUT.read_text()))
