"""Step 8D.3B task 5A: eligible-games ledger. Synthetic scoreboards, a mocked provider, a fixed clock."""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from backend.scripts import research_eligible_games as eg
from backend.scripts import research_prospective_score as ps
from backend.tests import test_prospective_score as tps

FREEZE = datetime(2026, 11, 10, 18, 20, tzinfo=timezone.utc)


def ev(gid, tip, *, home="1", away="2", state="pre", name="STATUS_SCHEDULED", season_type=2, completed=None):
    done = state == "post" if completed is None else completed
    return {"id": gid, "season": {"type": season_type}, "status": {"type": {"state": state, "name": name, "completed": done}},
            "competitions": [{"date": tip.strftime("%Y-%m-%dT%H:%MZ"), "competitors": [
                {"homeAway": "home", "team": {"id": home}}, {"homeAway": "away", "team": {"id": away}}]}]}


def final(e):
    return {**e, "status": {"type": {"state": "post", "name": "STATUS_FINAL", "completed": True}}}


class Provider:
    """Mocked ESPN scoreboard: per Eastern date, a list of events; dates in `down` raise."""

    def __init__(self):
        self.by_date, self.down, self.calls = {}, set(), []

    def __call__(self, d):
        self.calls.append(d)
        if d in self.down:
            raise ConnectionError("ESPN 503")
        return {"events": list(self.by_date.get(d, []))}


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def et(t):
    return t.astimezone(eg.EASTERN).strftime("%Y%m%d")


@pytest.fixture
def env(tmp_path):
    clock = Clock(datetime(2026, 11, 11, 12, tzinfo=timezone.utc))
    return {"ledger": eg.Ledger(tmp_path / "ledger", clock=clock), "clock": clock, "p": Provider(), "tmp": tmp_path}


def slate(env, day, games):
    env["p"].by_date[day] = games


def scan_at(env, when, dates):
    env["clock"].t = when
    return eg.scan(env["ledger"], dates, env["p"])


TIPS = [datetime(2026, 11, 12, 0, 30, tzinfo=timezone.utc), datetime(2026, 11, 12, 3, 0, tzinfo=timezone.utc)]
D1 = et(TIPS[0])                     # both are Wednesday Nov 11 in Eastern time
AS_OF = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)


def complete_slate(env):
    pre = [ev("401", TIPS[0]), ev("402", TIPS[1], home="3", away="4")]
    slate(env, D1, pre)
    scan_at(env, datetime(2026, 11, 11, 15, tzinfo=timezone.utc), [D1])
    slate(env, D1, [final(e) for e in pre])
    scan_at(env, datetime(2026, 11, 13, 6, tzinfo=timezone.utc), [D1])


def all_dates(env, upto):
    """Successful settled reads of every Eastern date from the freeze to `upto` (empty slates allowed)."""
    d = et(FREEZE)
    out = []
    while d <= et(upto):
        out.append(d)
        d = (datetime.strptime(d, "%Y%m%d") + timedelta(days=1)).strftime("%Y%m%d")
    return out


def settle_all(env, upto=AS_OF):
    scan_at(env, upto - timedelta(minutes=1), all_dates(env, upto))


def test_complete_slate_exports_the_contract(env):
    complete_slate(env)
    settle_all(env, AS_OF)
    x = eg.export(env["ledger"].lines(), FREEZE, AS_OF)
    assert x["complete"], x
    assert [g["game_id"] for g in x["eligible_games"]] == ["401", "402"]
    g = x["eligible_games"][0]
    assert {"game_id", "scheduled_tipoff_utc", "season_type"} <= set(g) and g["season_type"] == 2
    assert g["first_observed_at_utc"] == "2026-11-11T15:00:00Z" and g["schedule_corrections"] == 1   # pre -> final


def test_schedule_correction_keeps_first_observation_and_latest_tipoff(env):
    e = ev("401", TIPS[0])
    slate(env, D1, [e])
    scan_at(env, datetime(2026, 11, 11, 15, tzinfo=timezone.utc), [D1])
    moved = ev("401", TIPS[0] + timedelta(minutes=45))                 # delayed tip-off
    slate(env, D1, [moved])
    r = scan_at(env, datetime(2026, 11, 11, 20, tzinfo=timezone.utc), [D1])
    assert r["changed"] == ["401"]
    slate(env, D1, [final(moved)])
    settle_all(env)
    x = eg.export(env["ledger"].lines(), FREEZE, AS_OF)
    assert x["complete"] and x["eligible_games"][0]["scheduled_tipoff_utc"] == "2026-11-12T01:15:00Z"
    assert x["eligible_games"][0]["first_observed_at_utc"] == "2026-11-11T15:00:00Z"
    hist = x["schedule_corrections"]["401"]
    assert hist[0]["changed_fields"] == ["scheduled_tipoff_utc"] and hist[0]["previous"]["scheduled_tipoff_utc"] == "2026-11-12T00:30:00Z"


def test_postponed_games_are_excluded_and_a_rescheduled_game_returns(env):
    slate(env, D1, [ev("401", TIPS[0]), ev("402", TIPS[1], home="3", away="4")])
    scan_at(env, datetime(2026, 11, 11, 15, tzinfo=timezone.utc), [D1])
    slate(env, D1, [ev("401", TIPS[0], name="STATUS_POSTPONED"), final(ev("402", TIPS[1], home="3", away="4"))])
    settle_all(env)
    x = eg.export(env["ledger"].lines(), FREEZE, AS_OF)
    assert x["complete"] and x["excluded"] == {"401": "postponed"} and [g["game_id"] for g in x["eligible_games"]] == ["402"]
    new_tip = datetime(2026, 11, 13, 0, 30, tzinfo=timezone.utc)
    slate(env, et(new_tip), [final(ev("401", new_tip))])
    later = AS_OF + timedelta(days=2)
    settle_all(env, later)
    x = eg.export(env["ledger"].lines(), FREEZE, later)
    assert x["complete"] and [g["game_id"] for g in x["eligible_games"]] == ["401", "402"]
    assert x["eligible_games"][0]["scheduled_tipoff_utc"] == "2026-11-13T00:30:00Z"


def test_duplicates_are_logged_once_and_never_double_counted(env):
    e = ev("401", TIPS[0])
    slate(env, D1, [e, e, {**e, "season": {"type": 3}}])
    r = scan_at(env, datetime(2026, 11, 11, 15, tzinfo=timezone.utc), [D1, D1])
    assert r["duplicates"] == ["401", "401"]
    assert sum(1 for line in env["ledger"].lines() if line["event"] == "game_observed") == 1
    slate(env, D1, [final(e)])
    settle_all(env)
    assert [g["game_id"] for g in eg.export(env["ledger"].lines(), FREEZE, AS_OF)["eligible_games"]] == ["401"]


def test_provider_outage_is_recorded_and_blocks_a_final_denominator(env):
    complete_slate(env)
    env["p"].down = {D1}                                     # the game date itself is unreadable at settle time
    r = scan_at(env, AS_OF - timedelta(minutes=1), all_dates(env, AS_OF))
    assert r["failed"] == [D1]
    ledger_only_failed = eg.Ledger(env["tmp"] / "l2", clock=env["clock"])
    eg.scan(ledger_only_failed, all_dates(env, AS_OF), env["p"])
    x = eg.export(ledger_only_failed.lines(), FREEZE, AS_OF)
    hole = {d["date_et"]: d for d in x["dates_without_settled_read"]}
    assert not x["complete"] and hole[D1] == {"date_et": D1, "failed_reads": 1, "successful_reads": 0}
    # the first ledger still read D1 successfully after it settled (13 Nov), so its outage leaves no hole
    assert eg.export(env["ledger"].lines(), FREEZE, AS_OF)["complete"]
    env["p"].down = set()                                    # a later successful read closes the hole
    eg.scan(ledger_only_failed, [D1], env["p"])
    assert D1 not in {d["date_et"] for d in eg.export(ledger_only_failed.lines(), FREEZE, AS_OF)["dates_without_settled_read"]}


def test_tipped_game_never_seen_final_is_unresolved(env):
    slate(env, D1, [ev("401", TIPS[0])])
    scan_at(env, datetime(2026, 11, 11, 15, tzinfo=timezone.utc), [D1])
    slate(env, D1, [ev("401", TIPS[0], state="in", name="STATUS_IN_PROGRESS")])
    settle_all(env)
    x = eg.export(env["ledger"].lines(), FREEZE, AS_OF)
    assert not x["complete"] and x["unresolved"][0]["game_id"] == "401" and x["eligible_games"] == []


def test_play_in_and_playoffs_count_preseason_and_all_star_do_not(env):
    tips = [TIPS[0] + timedelta(minutes=i) for i in range(5)]
    games = [ev("501", tips[0], season_type=5), ev("502", tips[1], season_type=3), ev("503", tips[2], season_type=1),
             ev("504", tips[3], home="31", away="32"), ev("505", tips[4], season_type=2)]
    slate(env, D1, [final(g) for g in games])
    settle_all(env)
    x = eg.export(env["ledger"].lines(), FREEZE, AS_OF)
    assert [g["game_id"] for g in x["eligible_games"]] == ["501", "502", "505"]
    assert x["excluded"] == {"503": "season_type_1", "504": "not_two_nba_franchises"}


def test_unsettled_recent_dates_are_reported(env):
    complete_slate(env)
    settle_all(env)
    x = eg.export(env["ledger"].lines(), FREEZE, datetime(2026, 11, 12, 12, tzinfo=timezone.utc))
    assert not x["complete"] and D1 in x["dates_not_yet_settled"]


def test_tampered_ledger_is_an_integrity_failure(env, capsys):
    complete_slate(env)
    path = env["ledger"].path
    lines = path.read_text().splitlines()
    doc = json.loads(lines[1])
    doc["game"]["scheduled_tipoff_utc"] = "2026-11-13T00:00:00Z"
    lines[1] = json.dumps(doc)
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(eg.LedgerCorrupt):
        env["ledger"].lines()
    code = eg.main(["export", "--ledger", str(env["tmp"] / "ledger"), "--freeze-utc", "2026-11-10T18:20:00Z",
                    "--as-of", "2026-11-14T12:00:00Z"])
    assert code == eg.EXIT_INTEGRITY and json.loads(capsys.readouterr().out)["status"] == "integrity_failure"


def test_cli_scan_and_export(env, capsys):
    pre = [ev("401", TIPS[0])]
    env["p"].by_date[D1] = [final(e) for e in pre]
    args = ["--ledger", str(env["tmp"] / "ledger")]
    clock = Clock(AS_OF - timedelta(minutes=1))
    assert eg.main(["scan", *args, "--dates", *all_dates(env, AS_OF)], fetch=env["p"], clock=clock) == 0
    capsys.readouterr()
    out = env["tmp"] / "eligible.json"
    exp = ["export", *args, "--freeze-utc", "2026-11-10T18:20:00Z", "--as-of", "2026-11-14T12:00:00Z", "--out", str(out)]
    assert eg.main(exp) == 0 and json.loads(capsys.readouterr().out)["written"] == str(out)
    assert [g["game_id"] for g in json.loads(out.read_text())] == ["401"] and not os.access(out, os.W_OK)
    assert eg.main(exp) == eg.EXIT_EXISTS
    capsys.readouterr()
    env["p"].down = {D1}
    assert eg.main(["scan", *args, "--dates", D1], fetch=env["p"], clock=clock) == eg.EXIT_REFUSED
    assert json.loads(capsys.readouterr().out)["status"] == "provider_failure"
    with pytest.raises(SystemExit) as e:
        eg.main(["scan", *args, "--dates", "Nov11"], fetch=env["p"])
    assert e.value.code == 2


# --------------------------------------------------------------------------- scorer integration


def ledger_for(world, root, *, drop=()):
    """A ledger built from the synthetic world's schedule (all final), independent of its records."""
    clock = Clock(world.as_of - timedelta(minutes=1))
    led = eg.Ledger(root, clock=clock)
    p = Provider()
    for g in world.games:
        tip = datetime.fromisoformat(g["scheduled_tipoff_utc"].replace("Z", "+00:00"))
        p.by_date.setdefault(et(tip), []).append(final(ev(g["game_id"], tip, season_type=g["season_type"])))
    eg.scan(led, all_dates(None, world.as_of), p)
    return root


def test_denominator_includes_games_without_any_prediction(tmp_path, capsys):
    w = tps.World(tmp_path / "w", days=4, games_per_day=2, players=5)
    led = ledger_for(w, tmp_path / "ledger")
    shutil.rmtree(w.store / "predictions")                      # nothing was captured at all
    w.store.joinpath("predictions").mkdir()
    code = ps.main(["status", "--store", str(w.store), "--ledger", str(led), "--freeze-utc", tps.iso(tps.FREEZE),
                    "--as-of", tps.iso(w.as_of)])
    s = json.loads(capsys.readouterr().out)
    assert code == 0 and s["eligible_games"] == 8 and s["captured_primary_windows"] == 0 and s["capture_rate"] == 0
    assert len(s["missed_primary_windows"]) == 8 and s["eligible_games_source"] == "ledger"
    assert any("capture_rate" in a for a in s["alerts"])
    for word in ("rmse", "log_loss", "decile", "brier", "auc", "verdict"):
        assert word not in json.dumps(s).lower()


def test_missing_windows_lower_capture_but_never_the_denominator(tmp_path, capsys):
    w = tps.World(tmp_path / "w", days=4, games_per_day=2, players=5)
    led = ledger_for(w, tmp_path / "ledger")
    gone = w.games[3]["game_id"]
    shutil.rmtree(w.store / "predictions" / gone)
    ps.main(["status", "--store", str(w.store), "--ledger", str(led), "--freeze-utc", tps.iso(tps.FREEZE),
             "--as-of", tps.iso(w.as_of)])
    s = json.loads(capsys.readouterr().out)
    assert s["eligible_games"] == 8 and s["captured_primary_windows"] == 7 and s["missed_primary_windows"] == [gone]
    assert s["ledger"]["complete"] is True


def test_analyze_refuses_an_incomplete_ledger(tmp_path, capsys):
    w = tps.World(tmp_path / "w", days=4, games_per_day=2, players=5)
    led = ledger_for(w, tmp_path / "ledger")
    late = w.as_of - timedelta(days=2)                          # the last games are not settled yet
    code = ps.main(["analyze", "--store", str(w.store), "--ledger", str(led), "--freeze-utc", tps.iso(tps.FREEZE),
                    "--as-of", tps.iso(late)])
    r = json.loads(capsys.readouterr().out)
    assert (code, r["status"]) == (ps.EXIT_REFUSED, "ledger_incomplete")


def test_ledger_and_file_sources_are_exclusive(tmp_path):
    with pytest.raises(SystemExit) as e:
        ps.main(["status", "--store", "s", "--ledger", "l", "--eligible-games", "e", "--freeze-utc",
                 "2026-11-10T18:20:00Z", "--as-of", "2026-11-14T12:00:00Z"])
    assert e.value.code == 2


# --------------------------------------------------------------------------- automatic backlog recovery (cycles)

from backend.scripts import research_prospective_cycle as cyc  # noqa: E402
from backend.services.research import pregame_collection_ops as pco  # noqa: E402
from backend.services.research import warehouse_release as wr  # noqa: E402

SEASON_START = datetime(2026, 11, 12, 0, 30, tzinfo=timezone.utc)      # Wed 11 Nov ET, one game a night


class Season:
    """One synthetic game per Eastern night; the provider reports pre/final from the clock; outages raise."""

    def __init__(self, nights=70):
        self.tips = {f"7{n:05d}": SEASON_START + timedelta(days=n) for n in range(nights)}
        self.now, self.down, self.fail_dates, self.calls = SEASON_START - timedelta(hours=10), False, {}, []

    def clock(self):
        return self.now

    def scoreboard(self, d):
        self.calls.append(d)
        if self.down or self.fail_dates.get(d, 0) > 0:
            if d in self.fail_dates:
                self.fail_dates[d] -= 1
            raise ConnectionError("ESPN 503")
        out = []
        for gid, tip in self.tips.items():
            if et(tip) == d:
                done = self.now >= tip + timedelta(hours=3)
                out.append(final(ev(gid, tip)) if done else ev(gid, tip))
        return {"events": out}

    def deps(self):
        def never(*a):
            raise AssertionError("no capture, inference or outcome may run in a schedule-only test")
        games = [(g, "1", "2", t) for g, t in self.tips.items()]
        src = pco.fake_sources(games, self.clock)
        down_src = lambda: (_ for _ in ()).throw(ConnectionError("ESPN 503"))
        sources = type(src)(schedule=(down_src if self.down else src.schedule), roster=src.roster,
                            injuries=src.injuries)
        return cyc.Deps(clock=self.clock, scoreboard=self.scoreboard, snapshot_sources=sources, capture=never,
                        transport=wr.GitHubTransport("o/r", runner=lambda a: b""), outcome_fetch=never)


def run_cycle(season, store, k):
    return cyc.cycle(store, store.parent / "tmp", FREEZE, season.deps(), f"c{k}")


def outage(tmp_path, days):
    """Healthy for 3 nights, provider down for `days` (one cycle a day), then hourly cycles until caught up."""
    s, store, k, out = Season(), tmp_path / "store", 0, {"cycles_to_recover": 0, "backlog": []}
    for _ in range(3):
        s.now += timedelta(days=1); k += 1; run_cycle(s, store, k)
    s.down = True
    for _ in range(days):
        s.now += timedelta(days=1); k += 1
        r = run_cycle(s, store, k)
        assert r["exit_code"] == cyc.EXIT_DEGRADED
    s.down = False
    while True:
        s.now += timedelta(hours=1); k += 1
        s.calls.clear()
        r = run_cycle(s, store, k)
        out["cycles_to_recover"] += 1
        out["backlog"].append(r["backlog"])
        assert len(r["backlog"]["scanned"]) <= eg.BACKLOG_LIMIT
        assert r["backlog"]["scanned"] == sorted(r["backlog"]["scanned"])        # oldest first
        assert len(s.calls) <= 5 + eg.BACKLOG_LIMIT                              # rolling window + backlog only
        if r["backlog"]["outstanding_after"] == 0:
            break
        assert out["cycles_to_recover"] < 20
    out.update(season=s, store=store, k=k, last=r)
    return out


@pytest.mark.parametrize("days", [4, 7, 14, 30])
def test_extended_outages_recover_oldest_first_within_the_cap(tmp_path, days):
    o = outage(tmp_path, days)
    lost = sum(len(b["scanned"]) for b in o["backlog"])        # dates the rolling window could not reach
    assert lost >= days - 4 and o["cycles_to_recover"] == max(1, -(-lost // eg.BACKLOG_LIMIT))
    s = o["season"]
    lines = eg.Ledger(o["store"] / "eligible").lines()
    assert eg.unsettled_dates(eg.state(lines), FREEZE, s.now) == []
    x = eg.export(lines, FREEZE, s.now)
    # recovered: nothing unread or unresolved; only nights that have not settled yet remain open
    assert x["dates_without_settled_read"] == [] and x["unresolved"] == []
    assert all(eg._date_settled_at(d) > s.now for d in x["dates_not_yet_settled"])
    assert len(x["eligible_games"]) == sum(1 for t in s.tips.values() if FREEZE < t <= s.now)
    # idempotent: once caught up, a cycle reads only the rolling window
    s.calls.clear(); s.now += timedelta(hours=1)
    r = run_cycle(s, o["store"], o["k"] + 1)
    assert r["backlog"] == {"scanned": [], "failed": [], "outstanding_after": 0, "observed": 0, "changed": 0}
    assert len(s.calls) == 5


def test_missed_windows_stay_missed_after_recovery(tmp_path, capsys):
    o = outage(tmp_path, 14)
    store = o["store"]
    assert not (store / "predictions").exists() and not (store / "snapshots").exists()
    st = o["last"]["status"]
    assert st["captured_primary_windows"] == 0 and st["eligible_games"] > 10
    assert len(st["missed_primary_windows"]) == st["eligible_games"]
    events = [json.loads(line) for f in sorted((store / "ledger").glob("*.jsonl")) for line in f.read_text().splitlines()]
    assert not any(e["event"] in ("captured", "inference_attempt") for e in events)


def test_repeated_failures_are_retried_until_they_recover(tmp_path):
    s, store = Season(), tmp_path / "store"
    s.now = SEASON_START + timedelta(days=10)
    stubborn = et(SEASON_START + timedelta(days=1))
    s.fail_dates = {stubborn: 3}
    seen = []
    for k in range(6):
        s.now += timedelta(hours=1)
        r = run_cycle(s, store, k)
        seen.append((stubborn in r["backlog"]["failed"], stubborn in r["backlog"]["scanned"]))
    assert seen[:3] == [(True, False)] * 3 and seen[3] == (False, True) and seen[4:] == [(False, False)] * 2
    assert s.calls.count(stubborn) == 4                    # three failures, one success, then never again


def test_schedule_correction_during_an_outage_is_recorded_on_recovery(tmp_path):
    s, store = Season(), tmp_path / "store"
    s.now = SEASON_START - timedelta(hours=5)
    run_cycle(s, store, 0)                                  # first night seen as scheduled
    s.down = True
    s.tips["700000"] = SEASON_START + timedelta(minutes=50)  # delayed while nobody was reading
    s.now = SEASON_START + timedelta(days=12)
    run_cycle(s, store, 1)
    s.down = False
    for k in range(2, 6):
        s.now += timedelta(hours=1)
        run_cycle(s, store, k)
    hist = eg.export(eg.Ledger(store / "eligible").lines(), FREEZE, s.now)["schedule_corrections"]["700000"]
    assert {"scheduled_tipoff_utc", "state", "status_name"} <= {f for h in hist for f in h["changed_fields"]}


def test_outstanding_backlog_blocks_the_final_analysis(tmp_path, capsys):
    s, store = Season(), tmp_path / "store"
    s.now = SEASON_START + timedelta(days=60)
    s.down = True
    run_cycle(s, store, 0)
    s.down = False
    r = run_cycle(s, store, 1)
    assert r["backlog"]["outstanding_after"] > 0 and any(d.startswith("backlog_outstanding") for d in r["degraded"])
    code = ps.main(["analyze", "--store", str(store), "--ledger", str(store / "eligible"),
                    "--freeze-utc", eg.snaps.iso(FREEZE), "--as-of", eg.snaps.iso(s.now)])
    out = json.loads(capsys.readouterr().out)
    assert (code, out["status"]) == (ps.EXIT_REFUSED, "ledger_incomplete")


def test_range_comes_from_the_calendar_not_from_past_scans():
    lines = []                                              # nothing ever read
    b = eg.backlog(lines, FREEZE, FREEZE + timedelta(days=20))
    assert b["dates"][0] == et(FREEZE) and len(b["dates"]) == eg.BACKLOG_LIMIT and b["outstanding"] >= 18


# --------------------------------------------------------------------------- final-status interpretation (8D.3D)

import copy  # noqa: E402

from backend.services.data.espn_loader import ESPNLoader  # noqa: E402
from backend.services.data.warehouse import Warehouse  # noqa: E402

CAPTURED = json.loads((eg.ROOT / "backend/tests/fixtures/espn_summary_final_401909876.json").read_text())
LIVE = json.loads((eg.ROOT / "backend/tests/fixtures/espn_summary_live_401909877.json").read_text())


def captured_event(src=CAPTURED, **status):
    """A scoreboard event built from a captured ESPN summary header (real team, score and status blocks)."""
    h = copy.deepcopy(src["header"])
    comp = h["competitions"][0]
    st = copy.deepcopy(comp["status"])
    for k, v in status.items():
        if v is _DROP:
            st["type"].pop(k, None)
        else:
            st["type"][k] = v
    comp = {**comp, "status": st}
    return {"id": h["id"], "date": comp["date"], "season": h["season"], "status": st, "competitions": [comp]}


_DROP = object()

CASES = [  # (status overrides, expected class, expected reason)
    ({}, "final", "STATUS_FINAL"),
    ({"name": "STATUS_FINAL_OT", "detail": "Final/OT"}, "final", "STATUS_FINAL_OT"),
    ({"name": "STATUS_FINAL_2OT"}, "final", "STATUS_FINAL_2OT"),                       # another final name
    ({"name": "STATUS_END_OF_GAME"}, "final", "STATUS_END_OF_GAME"),                   # unknown name, post+completed
    ({"name": "STATUS_POSTPONED", "state": "post", "completed": True}, "excluded", "postponed"),
    ({"name": "STATUS_SUSPENDED", "state": "in", "completed": False}, "excluded", "suspended"),
    ({"name": "STATUS_CANCELED", "state": "post", "completed": False}, "excluded", "cancelled"),
    ({"name": "STATUS_FORFEIT", "state": "post", "completed": True}, "excluded", "forfeit"),
    ({"name": "STATUS_IN_PROGRESS", "state": "in", "completed": False}, "pending", "in"),
    ({"name": "STATUS_SCHEDULED", "state": "pre", "completed": False}, "pending", "pre"),
    ({"state": "post", "completed": False}, "invalid", "post_but_not_completed"),       # contradictory
    ({"state": "in", "completed": True}, "invalid", "completed_but_state_in"),          # contradictory
    ({"completed": _DROP}, "invalid", "status_fields_missing_or_unexpected"),
    ({"completed": "true"}, "invalid", "status_fields_missing_or_unexpected"),          # not a bool
    ({"state": _DROP}, "invalid", "status_fields_missing_or_unexpected"),
    ({"state": "final"}, "invalid", "status_fields_missing_or_unexpected"),
    ({"name": ""}, "invalid", "status_fields_missing_or_unexpected"),
]


@pytest.mark.parametrize("over,cls,reason", CASES)
def test_status_interpretation_and_loader_parity(tmp_path, over, cls, reason):
    event = captured_event(**over)
    rec = eg._games({"events": [event]})["games"][event["id"]]
    assert eg.status_class(rec) == (cls, reason)
    # the warehouse loader decides "final" the same way, on the same event
    wh = Warehouse(tmp_path / "w.sqlite")
    wh.migrate()
    game_row, _ = ESPNLoader(wh).parse_event(event)
    loader_final = game_row is not None
    if cls == "invalid":
        # malformed status: the ledger is stricter than the loader (fails closed), never looser
        assert reason in ("status_fields_missing_or_unexpected", "post_but_not_completed",
                          "completed_but_state_in")
    else:
        assert loader_final == (cls == "final")
    assert not (cls == "final" and not loader_final)


def test_captured_live_game_is_pending_and_status_from_competition_is_read(tmp_path):
    rec = eg._games({"events": [captured_event(LIVE)]})["games"]
    assert eg.status_class(next(iter(rec.values()))) == ("pending", "in")
    ev_ = captured_event()
    del ev_["status"]                                     # status only on the competition, as the loader allows
    rec = eg._games({"events": [ev_]})["games"][ev_["id"]]
    assert eg.status_class(rec) == ("final", "STATUS_FINAL")


def _ledger_with(env, events):
    slate(env, D1, events)
    scan_at(env, AS_OF - timedelta(minutes=1), all_dates(env, AS_OF))
    return eg.export(env["ledger"].lines(), FREEZE, AS_OF)


def test_completed_games_enter_the_denominator_whatever_the_final_name(env):
    tips = [TIPS[0] + timedelta(minutes=i) for i in range(4)]
    games = [ev("601", tips[0], state="post", name="STATUS_FINAL"),
             ev("602", tips[1], state="post", name="STATUS_FINAL_OT"),
             ev("603", tips[2], state="post", name="STATUS_FINAL_3OT"),
             ev("604", tips[3], state="post", name="STATUS_POSTPONED")]
    x = _ledger_with(env, games)
    assert x["complete"] and [g["game_id"] for g in x["eligible_games"]] == ["601", "602", "603"]
    assert x["excluded"] == {"604": "postponed"}


@pytest.mark.parametrize("bad", [{"state": "post", "completed": False}, {"state": "in", "completed": True},
                                 {"completed": None}, {"state": None}])
def test_contradictory_or_missing_status_stays_unresolved(env, bad):
    e = ev("605", TIPS[0], state="post", name="STATUS_FINAL")
    e["status"]["type"].update(bad)
    x = _ledger_with(env, [e])
    assert not x["complete"] and x["eligible_games"] == [] and x["excluded"] == {}
    assert x["unresolved"][0]["game_id"] == "605" and x["unresolved"][0]["status_class"][0] == "invalid"


def test_a_later_completed_read_resolves_and_is_recorded_as_a_correction(env):
    e = ev("606", TIPS[0], state="post", name="STATUS_FINAL", completed=False)       # provider mid-update
    slate(env, D1, [e])
    scan_at(env, datetime(2026, 11, 12, 6, tzinfo=timezone.utc), [D1])
    slate(env, D1, [final(ev("606", TIPS[0]))])
    settle_all(env)
    lines = env["ledger"].lines()
    x = eg.export(lines, FREEZE, AS_OF)
    assert x["complete"] and [g["game_id"] for g in x["eligible_games"]] == ["606"]
    assert [h["changed_fields"] for h in x["schedule_corrections"]["606"]] == [["completed"]]
