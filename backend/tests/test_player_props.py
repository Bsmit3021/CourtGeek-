"""The Odds API player-prop publisher. Recorded fixtures; no network."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from backend.scripts import build_player_props as script
from backend.scripts.build_player_props import QuotaExhausted, eastern_day, fresh, paced_events, build, match_event, norm_name, pair_props, roster_lookup

FIXTURES = Path(__file__).parent / "fixtures"
EVENTS = json.loads((FIXTURES / "odds_api_events.json").read_text())
ODDS = json.loads((FIXTURES / "odds_api_event_props_bkn_atl.json").read_text())
NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)
BKN_ATL = "ee45341df802cfb42dd48f1ad60c8b81"


def team(abbreviation, name):
    return {"abbreviation": abbreviation, "name": name}


GAMES = [{"game_id": "401909300", "date_utc": "2026-11-08T00:00:00+00:00",
          "home": team("ATL", "Atlanta Hawks"), "away": team("BKN", "Brooklyn Nets")}]
ROSTER = {"fields": ["athlete_id", "name", "team_espn_id", "team_abbreviation", "position"], "players": [
    ["2490149", "CJ McCollum", "1", "ATL", "G"], ["4278104", "Michael Porter Jr.", "17", "BKN", "F"],
    ["4431680", "Onyeka Okongwu", "1", "ATL", "F"], ["4701233", "Craig Porter Jr.", "5", "CLE", "G"],
    ["9", "Dyson Daniels", "1", "ATL", "G"], ["10", "Dyson Daniels", "17", "BKN", "G"],
]}


def test_names_normalise_punctuation_and_suffixes_only():
    assert norm_name("C.J. McCollum") == norm_name("CJ McCollum")
    assert norm_name("Michael Porter Jr") == norm_name("Michael Porter Jr.")
    assert norm_name("Lu Dort") != norm_name("Luguentz Dort")


def test_event_joins_one_game_by_teams_and_time_or_none():
    event = next(e for e in EVENTS if e["id"] == BKN_ATL)
    assert match_event(event, GAMES)["game_id"] == "401909300"
    assert match_event({**event, "home_team": "Brooklyn Nets", "away_team": "Atlanta Hawks"}, GAMES) is None
    assert match_event({**event, "commence_time": "2026-11-12T00:40:00Z"}, GAMES) is None
    assert match_event(event, GAMES + [dict(GAMES[0], game_id="dup")]) is None


def test_prices_pair_exactly_and_ambiguous_or_unknown_players_are_rejected():
    rows, dropped = pair_props(ODDS, roster_lookup(ROSTER, ("ATL", "BKN")))
    ids = {r["athlete_id"] for r in rows}
    assert ids == {"2490149", "4278104", "4431680"}  # Dyson Daniels is ambiguous here
    assert dropped["unmatched_players"] == 8  # 11 names, 3 verified
    cj = [r for r in rows if r["athlete_id"] == "2490149" and r["bookmaker_key"] == "fanduel" and r["market"] == "player_points"]
    assert len(cj) == 1
    source = next(m for b in ODDS["bookmakers"] if b["key"] == "fanduel" for m in b["markets"] if m["key"] == "player_points")
    over = next(o for o in source["outcomes"] if o["description"] == "C.J. McCollum" and o["name"] == "Over")
    under = next(o for o in source["outcomes"] if o["description"] == "C.J. McCollum" and o["name"] == "Under")
    assert (cj[0]["line"], cj[0]["over"], cj[0]["under"]) == (over["point"], over["price"], under["price"])
    assert cj[0]["last_update"] == source["last_update"]


def test_a_lone_side_or_mismatched_line_is_dropped():
    payload = {"bookmakers": [{"key": "x", "title": "X", "markets": [{"key": "player_points", "last_update": "t", "outcomes": [
        {"name": "Over", "description": "CJ McCollum", "price": -110, "point": 20.5},
        {"name": "Under", "description": "CJ McCollum", "price": -110, "point": 21.5},
    ]}]}]}
    rows, dropped = pair_props(payload, roster_lookup(ROSTER, ("ATL",)))
    assert rows == [] and dropped["unpaired_prices"] == 2


def test_build_handles_errors_and_quota_without_inventing_rows():
    def odds(event_id):
        return ODDS if event_id == BKN_ATL else None
    payload = build(GAMES, ROSTER, EVENTS, odds, NOW, max_events=5)
    assert payload["status"] == "ok" and [g["game_id"] for g in payload["games"]] == ["401909300"]
    assert set(payload["players"]) == {"2490149", "4278104", "4431680"}
    assert payload["dropped"]["unmatched_events"] == len(EVENTS) - 1

    assert build(GAMES, ROSTER, EVENTS, lambda _: None, NOW, 5)["dropped"]["provider_errors"] == 1

    def exhausted(_):
        raise QuotaExhausted()
    out = build(GAMES, ROSTER, EVENTS, exhausted, NOW, 5)
    assert out["status"] == "quota_exhausted" and out["players"] == {}


def test_client_stops_on_quota_headers_and_429():
    def handler(request):
        if request.url.path.endswith("/events"):
            return httpx.Response(200, json=[], headers={"x-requests-remaining": "3"})
        return httpx.Response(429)
    client = script.Client("k", min_remaining=5, http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.events() == []
    with pytest.raises(QuotaExhausted):
        client.odds("e")
    client.remaining = None
    with pytest.raises(QuotaExhausted):
        client.odds("e")


def test_a_fresh_file_means_no_request(tmp_path, monkeypatch):
    out = tmp_path / "props.json"
    out.write_text(json.dumps({"generated_at": "2026-11-07T11:30:00Z", "slate_date": "2026-11-07"}))
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(script, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW),
                                                            "fromisoformat": staticmethod(datetime.fromisoformat)}))
    monkeypatch.setattr(script.Client, "get", lambda *a, **k: pytest.fail("no request expected"))
    assert script.main(["--out", str(out)]) == 0


def test_missing_key_is_an_error_not_an_empty_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    out = tmp_path / "props.json"
    assert script.main(["--out", str(out)]) == 1 and not out.exists()


def test_request_urls_are_never_logged():
    import logging
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


def test_budget_spreads_remaining_credits_over_the_days_left_in_the_month():
    # Nov 7 ET: 24 days left including today, 3 credits per event.
    assert paced_events(476, 30, NOW) == (476 - 30) // (3 * 24) == 6
    assert paced_events(100, 30, NOW) == 0          # too little left to spend daily
    assert paced_events(None, 30, NOW) == 0         # unknown quota spends nothing
    last_day = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
    assert paced_events(120, 30, last_day) == 30    # the last day may use the rest


def test_only_the_eastern_slate_is_requested_earliest_first_within_budget():
    games = [dict(GAMES[0])]
    seen = []

    def odds(event_id):
        seen.append(event_id)
        return ODDS
    # BKN @ ATL tips 00:40Z Nov 8 = Nov 7 ET.
    assert eastern_day(datetime(2026, 11, 8, 0, 40, tzinfo=timezone.utc)) == "2026-11-07"
    out = build(games, ROSTER, EVENTS, odds, NOW, max_events=5, slate_day="2026-11-08")
    assert seen == [] and out["games"] == []
    out = build(games, ROSTER, EVENTS, odds, NOW, max_events=5, slate_day="2026-11-07")
    assert seen == [BKN_ATL] and out["slate_date"] == "2026-11-07"
    seen.clear()
    out = build(games, ROSTER, EVENTS, odds, NOW, max_events=0, slate_day="2026-11-07")
    assert seen == [] and out["skipped_for_budget"] == 1


def test_a_file_for_another_slate_is_not_fresh(tmp_path):
    out = tmp_path / "props.json"
    out.write_text(json.dumps({"generated_at": "2026-11-07T11:30:00Z", "slate_date": "2026-11-06"}))
    from datetime import timedelta
    assert not fresh(out, NOW, timedelta(minutes=60), "2026-11-07")
    assert fresh(out, NOW, timedelta(minutes=60), "2026-11-06")


def test_nothing_fetched_leaves_the_published_file_untouched(tmp_path, monkeypatch):
    out = tmp_path / "props.json"
    out.write_text('{"keep": true}')
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(script, "FORECASTS", FIXTURES / "odds_api_events.json")
    monkeypatch.setattr(script.json, "loads", json.loads)

    def get(self, path, **params):
        self.remaining = 40  # under the reserve: budget is zero
        return []
    monkeypatch.setattr(script.Client, "get", get)
    monkeypatch.setattr(script, "FORECASTS", tmp_path / "f.json")
    (tmp_path / "f.json").write_text(json.dumps({"games": GAMES}))
    monkeypatch.setattr(script, "ROSTER", tmp_path / "r.json")
    (tmp_path / "r.json").write_text(json.dumps(ROSTER))
    assert script.main(["--out", str(out)]) == 0
    assert out.read_text() == '{"keep": true}'


def test_the_daily_workflow_runs_the_budgeted_publisher_and_commits_only_its_file():
    import yaml
    workflow = yaml.safe_load((Path(__file__).resolve().parents[2] / ".github/workflows/daily_forecast.yml").read_text())
    steps = [s for job in workflow["jobs"].values() for s in job["steps"]]
    publish = next(s for s in steps if s.get("id") == "player_props")
    assert publish["continue-on-error"] is True
    assert publish["env"]["ODDS_API_KEY"] == "${{ secrets.ODDS_API_KEY }}"
    assert "python -m backend.scripts.build_player_props" in publish["run"]
    assert "--max-events" not in publish["run"] and "--force" not in publish["run"]
    commit = next(s for s in steps if s.get("name") == "Commit sportsbook player props")
    assert "-- backend/data/courtgeek/player_props.json" in commit["run"]


class _FakeClient:
    """Events and odds from the recorded fixtures; counts odds requests."""

    def __init__(self, key, min_remaining, http=None):
        self.remaining, self.calls = None, []

    def events(self):
        self.remaining = _FakeClient.start
        return EVENTS

    def odds(self, event_id):
        self.calls.append(event_id)
        _FakeClient.requests.append(event_id)
        self.remaining -= 3
        return ODDS


def _setup_fill(tmp_path, monkeypatch, current):
    out = tmp_path / "player_props.json"
    if current is not None:
        out.write_text(json.dumps(current))
    monkeypatch.setenv("ODDS_API_KEY", "test-key")
    monkeypatch.setattr(script, "Client", _FakeClient)
    _FakeClient.requests = []
    return out


def test_nba_day_switches_at_one_am_eastern():
    assert script.nba_day(datetime(2026, 11, 12, 5, 59, tzinfo=timezone.utc)) == "2026-11-11"
    assert script.nba_day(datetime(2026, 11, 12, 6, 0, tzinfo=timezone.utc)) == "2026-11-12"


def test_fill_missing_never_merges_into_another_days_file_and_never_exceeds_the_days_allowance(tmp_path, monkeypatch):
    # A file from another slate is replaced by a normal run, never merged into.
    yesterday = {"schema_version": 1, "slate_date": "2000-01-01", "generated_at": "2000-01-01T00:00:00Z",
                 "games": [{"game_id": "old", "commence_time": "2000-01-01T00:00:00Z"}], "players": {"1": [{"game_id": "old"}]}}
    out = _setup_fill(tmp_path, monkeypatch, yesterday)
    _FakeClient.start = 0  # no credits: nothing fetched, the old file is left alone (and never shown for today)
    assert script.main(["--out", str(out), "--fill-missing", "--slate-date", "2099-01-01"]) == 0
    assert json.loads(out.read_text()) == yesterday and _FakeClient.requests == []


def test_fill_missing_budget_subtracts_requests_already_made_today(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    day = script.nba_day(now)
    spent_today = {"schema_version": 1, "slate_date": day, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "events_requested": 5, "games": [], "players": {}}
    out = _setup_fill(tmp_path, monkeypatch, spent_today)
    # Credits for exactly five events today (plus the reserve) were the whole
    # day's allowance, and five were already requested: nothing more is spent.
    import calendar
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo("America/New_York"))
    days_left = calendar.monthrange(local.year, local.month)[1] - local.day + 1
    _FakeClient.start = 30 + 5 * 3 * days_left - 5 * 3
    assert script.main(["--out", str(out), "--fill-missing"]) == 0
    assert _FakeClient.requests == []
    assert json.loads(out.read_text()) == spent_today


def test_merge_keeps_existing_games_and_adds_new_ones():
    current = {"games": [{"game_id": "g1", "commence_time": "2026-11-12T00:00:00Z"}], "players": {"1": [{"game_id": "g1", "line": 20.5}]},
               "dropped": {"unmatched_players": 1}, "events_requested": 1}
    new = {"games": [{"game_id": "g2", "commence_time": "2026-11-12T03:00:00Z"}], "players": {"1": [{"game_id": "g2", "line": 18.5}], "2": [{"game_id": "g2"}]},
           "dropped": {"unmatched_players": 2}, "events_requested": 2, "status": "ok", "slate_date": "2026-11-11"}
    merged = script.merge(current, new)
    assert [g["game_id"] for g in merged["games"]] == ["g1", "g2"]
    assert merged["players"]["1"] == [{"game_id": "g1", "line": 20.5}, {"game_id": "g2", "line": 18.5}]
    assert merged["dropped"]["unmatched_players"] == 3 and merged["events_requested"] == 3
