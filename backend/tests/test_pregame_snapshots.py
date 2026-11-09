"""Step 8D.3A pregame snapshot collector: deterministic, offline (no network)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from backend.services.research import pregame_snapshots as ps

TIP = datetime(2026, 11, 10, 0, 0, tzinfo=timezone.utc)


def scoreboard(tip=TIP, state="pre", gid="401909952", name="STATUS_SCHEDULED"):
    return {"events": [{"id": gid, "date": ps.iso(tip), "status": {"type": {"state": state, "name": name}},
                        "competitions": [{"date": ps.iso(tip), "competitors": [
                            {"homeAway": "home", "team": {"id": "1"}}, {"homeAway": "away", "team": {"id": "13"}}]}]}]}


def roster(team, players):
    return {"team": {"id": team}, "athletes": [{"id": a, "displayName": n} for a, n in players]}


ROSTERS = {"1": roster("1", [("100", "Trae Young"), ("101", "Jalen Johnson"), ("102", "Asa Newell")]),
           "13": roster("13", [("200", "LeBron James"), ("201", "Luka Doncic"), ("202", "Gabe Vincent")])}


def entry(name, aid=None, status="Out"):
    links = [{"href": f"https://www.espn.com/nba/player/_/id/{aid}/x"}] if aid else []
    return {"status": status, "date": "2026-11-08T22:15Z", "shortComment": "c",
            "athlete": {"displayName": name, "links": links}}


def injuries(*blocks):
    return {"injuries": [{"id": t, "displayName": t, "injuries": list(es)} for t, es in blocks]}


INJ = injuries(("1", [entry("Asa Newell", "102")]), ("13", [entry("Luka Dončić")]))


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def sources(sb=None, rosters=ROSTERS, inj=INJ, fail=()):
    def boom(what):
        raise ConnectionError(f"{what} down")
    return ps.Sources(schedule=(lambda: boom("schedule")) if "schedule" in fail else (lambda: sb or scoreboard()),
                      roster=lambda t: boom("roster") if f"roster:{t}" in fail else rosters[t],
                      injuries=(lambda: boom("injuries")) if "injuries" in fail else (lambda: inj))


def snap_now(t, **kw):
    g = ps.parse_schedule(scoreboard(**kw))[0]
    f = lambda src, p: ps.Fetched(src, src, t, p)
    return g, ps.build_snapshot(g, "T-90", t, f("schedule", scoreboard()), {k: f(k, v) for k, v in ROSTERS.items()},
                                f("injuries", INJ))


def one(root, gid="401909952", w="T-90"):
    files = sorted((root / "snapshots" / gid / w).glob("*.json"))
    assert len(files) == 1, files
    return files[0]


class TestPregameTimestamps:
    def test_window_status(self):
        assert ps.window_status("T-90", TIP, TIP - timedelta(minutes=92)) == "on_time"
        assert ps.window_status("T-90", TIP, TIP - timedelta(minutes=70)) == "late"
        assert ps.window_status("T-30", TIP, TIP - timedelta(minutes=120)) == "early"
        for t in (TIP, TIP + timedelta(seconds=1)):
            with pytest.raises(ps.Refused):
                ps.window_status("T-30", TIP, t)

    def test_post_tip_and_non_pregame_games_are_refused(self):
        with pytest.raises(ps.Refused):
            snap_now(TIP + timedelta(minutes=1))
        with pytest.raises(ps.Refused, match="not pregame"):
            snap_now(TIP - timedelta(minutes=90), state="in")

    def test_a_source_read_after_capture_is_refused(self):
        g = ps.parse_schedule(scoreboard())[0]
        t = TIP - timedelta(minutes=90)
        late = ps.Fetched("injuries", "u", t + timedelta(seconds=5), INJ)
        with pytest.raises(ps.Refused, match="after the capture"):
            ps.build_snapshot(g, "T-90", t, ps.Fetched("s", "u", t, {}),
                              {k: ps.Fetched(k, k, t, v) for k, v in ROSTERS.items()}, late)

    def test_due_windows(self):
        assert ps.due_windows(TIP, TIP - timedelta(hours=3)) == []
        assert ps.due_windows(TIP, TIP - timedelta(minutes=95)) == ["T-90"]
        assert ps.due_windows(TIP, TIP - timedelta(minutes=35)) == ["T-90", "T-30"]
        assert ps.due_windows(TIP, TIP) == []

    def test_timestamps_without_zone_are_rejected(self):
        with pytest.raises(ValueError):
            ps.parse_time("2026-11-10T00:00")
        assert ps.parse_time("2026-11-10T00:00Z") == TIP


class TestIdentity:
    def test_verified_id_and_conservative_name_match(self):
        _, s = snap_now(TIP - timedelta(minutes=90))
        by = {p["athlete_id"]: p for p in s["players"]}
        assert by["102"]["injury_match"] == "verified_id" and by["102"]["injury_status"] == "Out"
        assert by["201"]["injury_match"] == "name_unique_team"         # accent folded, no id in the report
        assert by["100"]["injury_match"] == "none_reported" and by["100"]["injury_status"] is None

    def test_unresolved_cases(self):
        r = {"1": ps.parse_roster(ROSTERS["1"], "1"), "13": ps.parse_roster(ROSTERS["13"], "13")}
        dup = {"1": r["1"] + [{"athlete_id": "103", "name": "Trae Young"}]}
        cases = [
            (r, [entry("Trae Young", "200")], "id_on_other_team_roster", "1"),
            (r, [entry("Ghost", "999")], "id_not_on_any_pregame_roster", "1"),
            (r, [entry("Someone Else", "100")], "id_name_disagree", "1"),
            (dup, [entry("Trae Young")], "name_ambiguous", "1"),
            (r, [entry("Unknown Guy")], "name_not_on_team_roster", "1"),
            ({"13": r["13"]}, [entry("Trae Young", "100")], "team_roster_unavailable", "1"),
        ]
        for rosters, es, reason, team in cases:
            m, u = ps.match_injuries(rosters, ps.injury_entries(injuries((team, es))))
            assert not m and u[0]["reason"] == reason, reason

    def test_two_reports_for_one_athlete_are_not_silently_merged(self):
        r = {"1": ps.parse_roster(ROSTERS["1"], "1")}
        m, u = ps.match_injuries(r, ps.injury_entries(injuries(("1", [entry("Asa Newell", "102"),
                                                                         entry("Asa Newell", "102", "Day-To-Day")]))))
        assert m["102"]["status"] == "Out" and u[0]["reason"] == "duplicate_report_for_athlete"

    def test_roster_for_wrong_team_is_rejected(self):
        with pytest.raises(ValueError):
            ps.parse_roster(ROSTERS["1"], "13")


class TestMissingAndUncertain:
    def test_missing_injury_report_is_unknown_not_healthy(self, tmp_path):
        store = ps.Store(tmp_path, Clock(TIP - timedelta(minutes=90)))
        out = ps.collect(store, sources(fail=("injuries",)))
        snap = json.loads(one(tmp_path).read_text())
        assert out["failures"] and snap["coverage"]["injury_report"] == "unavailable"
        assert {p["injury_match"] for p in snap["players"]} == {"report_unavailable"}
        assert {p["injury_status"] for p in snap["players"]} == {"unknown"}

    def test_missing_roster_and_roster_conflict(self, tmp_path):
        store = ps.Store(tmp_path, Clock(TIP - timedelta(minutes=90)))
        ps.collect(store, sources(fail=("roster:13",)))
        snap = json.loads(one(tmp_path).read_text())
        assert snap["coverage"]["rosters_missing"] == ["13"] and {p["team_id"] for p in snap["players"]} == {"1"}
        assert snap["sources"]["rosters"]["13"]["status"] == "unavailable"
        conflict = dict(ROSTERS, **{"13": roster("13", [("100", "Trae Young"), ("200", "LeBron James")])})
        store2 = ps.Store(tmp_path / "b", Clock(TIP - timedelta(minutes=90)))
        ps.collect(store2, sources(rosters=conflict))
        s2 = json.loads(one(tmp_path / "b").read_text())
        assert s2["coverage"]["roster_conflicts"] == 1
        assert {p["team_membership"] for p in s2["players"] if p["athlete_id"] == "100"} == {"roster_conflict"}


class TestStore:
    def test_duplicate_capture_is_skipped_not_overwritten(self, tmp_path):
        clock = Clock(TIP - timedelta(minutes=90))
        store = ps.Store(tmp_path, clock)
        ps.collect(store, sources())
        path = one(tmp_path)
        before = path.read_bytes()
        clock.t += timedelta(minutes=2)
        out = ps.collect(store, sources(inj=injuries()))
        assert not out["captured"] and path.read_bytes() == before
        assert not os.access(path, os.W_OK)
        with pytest.raises(FileExistsError):
            store.write(json.loads(before))

    def test_source_failure_writes_no_snapshot(self, tmp_path):
        store = ps.Store(tmp_path, Clock(TIP - timedelta(minutes=90)))
        out = ps.collect(store, sources(fail=("schedule",)))
        assert out["failures"] and not (tmp_path / "snapshots").exists()
        assert store.events()[-1]["event"] == "source_failure"

    def test_schedule_change_and_missing_game_are_logged(self, tmp_path):
        clock = Clock(TIP - timedelta(hours=5))
        store = ps.Store(tmp_path, clock)
        ps.collect(store, sources())
        moved = TIP + timedelta(hours=2)
        out = ps.collect(store, sources(sb=scoreboard(tip=moved)))
        assert out["schedule_changes"][0]["previous"]["scheduled_tipoff_utc"] == ps.iso(TIP)
        out = ps.collect(store, sources(sb=scoreboard(gid="401909999")))
        assert out["missing_games"] and out["missing_games"][0]["game"]["game_id"] == "401909952"

    def test_missed_window_is_logged_after_tipoff(self, tmp_path):
        clock = Clock(TIP - timedelta(hours=5))
        store = ps.Store(tmp_path, clock)
        ps.collect(store, sources())
        clock.t = TIP + timedelta(minutes=5)
        out = ps.collect(store, sources(sb=scoreboard(state="in")))
        assert {e["window"] for e in out["missed"]} == {"T-90", "T-30"} and not out["captured"]
        assert not ps.collect(store, sources(sb=scoreboard(state="in")))["missed"]      # logged once

    def test_late_capture_is_flagged_not_backdated(self, tmp_path):
        t = TIP - timedelta(minutes=60)
        ps.collect(ps.Store(tmp_path, Clock(t)), sources())
        s = json.loads(one(tmp_path).read_text())
        assert s["window_status"] == "late" and s["captured_at_utc"] == ps.iso(t)
        assert s["target_capture_utc"] == ps.iso(TIP - timedelta(minutes=90))


class TestIntegrity:
    def test_snapshot_is_reproducible_and_hash_verifies(self):
        t = TIP - timedelta(minutes=90)
        _, a = snap_now(t)
        _, b = snap_now(t)
        assert ps.canonical(a) == ps.canonical(b) and ps.verify(a)
        a["players"][0]["injury_status"] = "Out"
        assert not ps.verify(a)

    def test_tampered_snapshot_is_not_written(self, tmp_path):
        _, s = snap_now(TIP - timedelta(minutes=90))
        s["window_status"] = "on_time_backdated"
        with pytest.raises(ValueError):
            ps.Store(tmp_path).write(s)

    def test_candidates_come_only_from_pregame_rosters(self):
        _, s = snap_now(TIP - timedelta(minutes=90))
        assert s["candidate_population_source"] == ps.CANDIDATE_SOURCE
        ids = {a["id"] for r in ROSTERS.values() for a in r["athletes"]}
        assert {p["athlete_id"] for p in s["players"]} == ids

    def test_store_refuses_path_traversal(self, tmp_path):
        with pytest.raises(ValueError):
            ps.Store(tmp_path).window_dir("../x", "T-90")


# --------------------------------------------------------------------------- Step 8D.3B operations

import random  # noqa: E402
import subprocess  # noqa: E402

from backend.services.research import pregame_collection_ops as ops  # noqa: E402


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture()
def remote(tmp_path):
    """A bare 'research branch' remote and a function that makes configured clones of it."""
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "research", str(bare))
    seed = tmp_path / "seed"
    _git(tmp_path, "clone", "-q", str(bare), str(seed))
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
        _git(seed, "config", k, v)
    (seed / "README").write_text("research branch\n")
    _git(seed, "checkout", "-q", "-b", "research")
    _git(seed, "add", "README")
    _git(seed, "commit", "-q", "-m", "init")
    _git(seed, "push", "-q", "origin", "research")

    def clone(name):
        d = tmp_path / name
        _git(tmp_path, "clone", "-q", "-b", "research", str(bare), str(d))
        for k, v in (("user.name", name), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false"),
                     ("pull.rebase", "true")):
            _git(d, "config", k, v)
        return d
    return bare, clone


class TestSchedule:
    def test_cron_ticks_cover_game_hours_and_wrap_midnight(self):
        c = ops.Cron(10)
        day = datetime(2026, 11, 16, tzinfo=timezone.utc)
        ticks = c.ticks(day, day + timedelta(days=1))
        hours = {t.hour for t in ticks}
        assert hours == set(range(15, 24)) | set(range(0, 5)) and len(ticks) == 14 * 6
        assert all(t.minute % 10 == 0 for t in ticks)

    def test_every_window_gets_an_on_time_opportunity(self, tmp_path):
        games = ops.season_days(datetime(2026, 11, 16, tzinfo=timezone.utc), 2, seed=3)
        r = ops.simulate(games, ops.Cron(10), tmp_path)
        m = r["monitor"]
        assert m["windows_scheduled"] == 2 * len(games) and m["on_time_pct"] == 100.0
        assert not m["duplicate_windows"] and not m["integrity_failures"]

    def test_delayed_and_dropped_runs_are_reported_late_or_missed(self, tmp_path):
        games = [("900000001", "1", "2", datetime(2026, 11, 17, 0, 0, tzinfo=timezone.utc))]
        # hourly runs at 22:00 / 23:00 / 00:00: T-90 is first seen at T-60 (late); T-30 never before tip (missed)
        late = ops.simulate(games, ops.Cron(60), tmp_path / "a")
        assert late["monitor"]["by_status"] == {"late": 1, "missed": 1} and late["monitor"]["on_time_pct"] == 0.0
        dropped = ops.simulate(games, ops.Cron(10), tmp_path / "b", delay=lambda r: None)
        assert dropped["monitor"]["by_status"] == {"missed": 2}

    def test_simulation_is_deterministic(self, tmp_path):
        games = ops.season_days(datetime(2026, 11, 16, tzinfo=timezone.utc), 1, seed=5)
        d = lambda r: None if r.random() < 0.2 else r.expovariate(1 / 8)
        a = ops.simulate(games, ops.Cron(10), tmp_path / "a", delay=d, seed=9)["monitor"]
        b = ops.simulate(games, ops.Cron(10), tmp_path / "b", delay=d, seed=9)["monitor"]
        assert a == b


class TestBranchStorage:
    def _collect(self, root, t, shard):
        store = ps.Store(root, Clock(t), run={"github_run_id": shard}, shard=shard)
        ps.collect(store, sources())
        return store

    def test_concurrent_writers_merge_without_conflict(self, remote):
        bare, clone = remote
        a, b = clone("a"), clone("b")
        t = TIP - timedelta(minutes=90)
        self._collect(a, t, "101-1")
        self._collect(b, t + timedelta(seconds=30), "102-1")
        ra = ops.commit_append_only(a, "a", branch="research")
        rb = ops.commit_append_only(b, "b", branch="research")
        assert ra["pushed"] and rb["pushed"] and rb["attempts"] == 2          # rejected once, rebased, pushed
        c = clone("c")
        files = sorted(p.relative_to(c).as_posix() for p in (c / "snapshots").rglob("*.json"))
        assert len(files) == 2                                                  # both kept, never overwritten
        m = ops.monitor(ps.Store(c), TIP + timedelta(hours=1))
        assert m["duplicate_windows"] == ["401909952/T-90"]
        assert {p.name for p in (c / "ledger").iterdir()} == {"101-1.jsonl", "102-1.jsonl"}
        ev = ps.Store(c).events()
        assert {e["run"]["github_run_id"] for e in ev if e["event"] == "captured"} == {"101-1", "102-1"}

    def test_modifying_an_existing_capture_is_refused(self, remote):
        _, clone = remote
        a = clone("a")
        self._collect(a, TIP - timedelta(minutes=90), "1-1")
        ops.commit_append_only(a, "a", branch="research")
        f = one(a)
        os.chmod(f, 0o644)
        f.write_text(f.read_text().replace('"on_time"', '"late"'))
        with pytest.raises(ops.StorageFailure, match="non-append"):
            ops.commit_append_only(a, "tamper", branch="research")
        (a / "ledger" / "1-1.jsonl").unlink()
        with pytest.raises(ops.StorageFailure, match="non-append"):
            ops.commit_append_only(a, "delete", branch="research")

    def test_unreachable_remote_is_a_storage_failure(self, remote, tmp_path):
        _, clone = remote
        a = clone("a")
        _git(a, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))
        self._collect(a, TIP - timedelta(minutes=90), "1-1")
        with pytest.raises(ops.StorageFailure):
            ops.commit_append_only(a, "a", branch="research")
        assert one(a).exists()                     # local evidence kept for upload as a run artifact

    def test_nothing_new_commits_nothing(self, remote):
        _, clone = remote
        assert ops.commit_append_only(clone("a"), "x", branch="research") == {"committed": False, "reason": "nothing new"}


class TestMonitoring:
    def test_monitor_counts_failures_conflicts_and_integrity(self, tmp_path):
        conflict = dict(ROSTERS, **{"13": roster("13", [("100", "Trae Young"), ("200", "LeBron James")])})
        inj = injuries(("1", [entry("Ghost", "999")]))
        store = ps.Store(tmp_path, Clock(TIP - timedelta(minutes=90)))
        ps.collect(store, sources(rosters=conflict, inj=inj))
        store.clock.t = TIP - timedelta(minutes=30)
        ps.collect(store, sources(fail=("injuries",)))
        f = one(tmp_path, w="T-30")
        os.chmod(f, 0o644)
        f.write_text(f.read_text().replace('"report_unavailable"', '"none_reported"', 1))
        m = ops.monitor(store, TIP + timedelta(minutes=5))
        assert m["windows_scheduled"] == 2 and m["by_status"] == {"integrity_failure": 1, "on_time": 1}
        assert m["integrity_failures"] and m["roster_conflicts"] == 1
        assert m["injury_unresolved_by_reason"] == {"id_not_on_any_pregame_roster": 1}
        assert m["source_failures"] == {"injuries": 1}

    def test_postponed_games_are_excluded_and_listed(self, tmp_path):
        store = ps.Store(tmp_path, Clock(TIP - timedelta(hours=5)))
        ps.collect(store, sources(sb=scoreboard(name="STATUS_POSTPONED")))
        m = ops.monitor(store, TIP + timedelta(hours=1))
        assert m["postponed_or_cancelled"] == ["401909952"] and m["windows_scheduled"] == 0

    def test_snapshot_records_run_and_omits_free_text(self, tmp_path):
        store = ps.Store(tmp_path, Clock(TIP - timedelta(minutes=90)), run={"github_run_id": "7"}, shard="7-1")
        ps.collect(store, sources())
        s = json.loads(one(tmp_path).read_text())
        assert s["collection"]["github_run_id"] == "7" and s["schema_version"] == "pregame-snapshot-2"
        assert s["inference"] is None and all("injury_comment" not in p for p in s["players"])
        assert "c" not in {v for p in s["players"] for v in p.values()}

    def test_games_first_seen_after_a_window_are_unavailable_not_missed(self, tmp_path):
        store = ps.Store(tmp_path, Clock(TIP - timedelta(minutes=95)))       # collector alive in the T-90 window
        ps.collect(store, sources(sb=scoreboard(gid="401909999", tip=TIP + timedelta(days=1))))
        store.clock.t = TIP + timedelta(minutes=5)                             # game appears only after tip-off
        ps.collect(store, sources(sb=scoreboard(state="in")))
        m = ops.monitor(store, TIP + timedelta(minutes=5))
        assert m["unavailable_first_seen_after_window"] == ["401909952/T-90"]
        assert m["by_status"] == {"missed": 1}                                 # no run during T-30: missed
