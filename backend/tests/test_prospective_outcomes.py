"""Step 8D.3B task 3: outcome collector. Synthetic records + the captured ESPN summary fixture; no network."""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.scripts import research_prospective_outcomes as po
from backend.services.research import pregame_snapshots as snaps
from backend.services.research import warehouse_topup as wt

ROOT = Path(__file__).resolve().parents[2]
SUMMARY = json.loads((ROOT / "backend/tests/fixtures/espn_summary_final_401909876.json").read_text())
GID, HOME, AWAY = "401909876", "9", "7"
END = datetime(2026, 10, 27, 4, 20, tzinfo=timezone.utc)
LATER = END + timedelta(hours=25)


def summary(mutate=None):
    s = copy.deepcopy(SUMMARY)
    s["plays"] = [{"id": "1", "wallclock": "2026-10-27T02:10:00Z"}, {"id": "2", "wallclock": snaps.iso(END)}]
    if mutate:
        mutate(s)
    return s


def box_athletes(s, team):
    blk = next(b for b in s["boxscore"]["players"] if b["team"]["id"] == team)
    return blk["statistics"][0]["athletes"]


PLAYED, DNP, OTHER_TEAM = box_athletes(SUMMARY, HOME)[0]["athlete"]["id"], box_athletes(SUMMARY, HOME)[1]["athlete"]["id"], \
    box_athletes(SUMMARY, AWAY)[0]["athlete"]["id"]


def make_dnp(s):
    a = box_athletes(s, HOME)[1]
    a.update(didNotPlay=True, reason="COACH'S DECISION", stats=[])


def record(window="T-90", players=None, game=GID, schema="pregame-prediction-1"):
    """A SYNTHETIC sealed record (legacy schema: verified by content hash). Never a real prediction."""
    rec = {"schema_version": schema, "label": "RESEARCH_ONLY", "synthetic": True,
           "game": {"game_id": game, "home_team_id": HOME, "away_team_id": AWAY,
                    "scheduled_tipoff_utc": "2026-10-27T02:00:00Z"},
           "snapshot": {"window": window, "sha256": window * 8},
           "inferred_at_utc": "2026-10-27T00:30:00Z",
           "players": players or [
               {"athlete_id": PLAYED, "team_id": HOME, "status": "predicted", "predictions": {"participation_probability": 0.9}},
               {"athlete_id": DNP, "team_id": HOME, "status": "predicted", "predictions": {}},
               {"athlete_id": "9999999", "team_id": HOME, "status": "abstained", "predictions": {}},
               {"athlete_id": OTHER_TEAM, "team_id": HOME, "status": "predicted", "predictions": {}},
           ]}
    rec["record_sha256"] = snaps.content_sha256(rec)
    return rec


def put(store, rec):
    d = store / "predictions" / rec["game"]["game_id"] / rec["snapshot"]["window"]
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{rec['snapshot']['window']}.json"
    p.write_text(json.dumps(rec))
    os.chmod(p, 0o444)
    return p


@pytest.fixture
def store(tmp_path):
    s = tmp_path / "store"
    put(s, record("T-90"))
    put(s, record("T-30"))
    return s


def run(store, payload=None, retrieved=None, now=LATER, game=GID):
    fetched = wt.Fetched(payload if payload is not None else summary(make_dnp), retrieved or snaps.iso(now - timedelta(minutes=5)))
    return po.collect(store, game, lambda g: fetched, clock=lambda: now)


def outcome(store, r):
    return json.loads((store / r["outcome_record"]).read_text())


def test_collects_labels_and_stats_without_touching_predictions(store):
    before = {p: p.read_bytes() for p in store.rglob("predictions/**/*.json")}
    r = run(store)
    assert r["status"] == "ok" and po.exit_code(r) == po.EXIT_OK, r
    o = outcome(store, r)
    assert po.verify_outcome(o) and o["schema_version"] == "prospective-outcome-1"
    assert o["game_end_utc"] == snaps.iso(END) and len(o["prediction_record_sha256"]) == 2
    p = o["players"][PLAYED]
    assert p["label"] == "played" and p["minutes"] > 0 and None not in (p["pts"], p["reb"], p["ast"])
    assert p["source_hash"] and o["sources"]["summary"]["payload_sha256"] and o["sources"]["summary"]["retrieved_at"]
    d = o["players"][DNP]
    assert d["label"] == "dnp" and d["did_not_play"] is True and d["dnp_reason"] == "COACH'S DECISION"
    assert (d["minutes"], d["pts"], d["reb"], d["ast"]) == (None, None, None, None)      # never 0
    missing = o["players"]["9999999"]
    assert missing["label"] == "unknown" and missing["in_box_score"] is False and missing["pts"] is None
    assert not any(k in row for row in o["players"].values() for k in ("predictions", "participation_probability"))
    f = store / r["outcome_record"]
    assert not os.access(f, os.W_OK)
    assert {p: p.read_bytes() for p in store.rglob("predictions/**/*.json")} == before


def test_mismatched_player_team_is_never_scored_as_that_player(store):
    o = outcome(store, run(store))
    row = o["players"][OTHER_TEAM]
    assert row["label"] == "unknown" and row["pts"] is None
    assert any(f.startswith("box_team_") for f in row["flags"])


def test_missing_statistics_stay_null(store):
    def blank(s):
        make_dnp(s)
        a = box_athletes(s, HOME)[0]
        a["stats"] = ["--"] * len(a["stats"])
    o = outcome(store, run(store, summary(blank)))
    row = o["players"][PLAYED]
    assert row["label"] == "unknown" and (row["minutes"], row["pts"]) == (None, None)


def test_premature_collection_is_refused(store):
    for now in (END + timedelta(hours=23, minutes=59), END + timedelta(hours=1)):
        r = run(store, now=now)
        assert (r["status"], po.exit_code(r)) == ("premature", po.EXIT_REFUSED)
    assert not (store / "outcomes").exists()


def test_source_timestamps_are_checked(store):
    assert run(store, retrieved=snaps.iso(END + timedelta(hours=2)))["status"] == "source_too_early"
    assert run(store, retrieved=snaps.iso(LATER + timedelta(minutes=1)))["status"] == "source_invalid"
    assert run(store, retrieved="yesterday")["status"] == "source_invalid"
    r = run(store, summary(lambda s: s.pop("plays")))
    assert r["status"] == "game_end_unknown"
    assert run(store, summary(lambda s: s["plays"].append({"wallclock": "not-a-time"})))["status"] == "source_invalid"
    assert not (store / "outcomes").exists()


def test_incomplete_or_unfinished_games_are_refused(store):
    def live(s):
        s["header"]["competitions"][0]["status"]["type"].update(state="in", completed=False, name="STATUS_IN_PROGRESS")
    assert run(store, summary(live))["status"] == "game_not_final"
    def postponed(s):
        s["header"]["competitions"][0]["status"]["type"].update(name="STATUS_POSTPONED")
    assert run(store, summary(postponed))["status"] == "game_excluded"
    def empty(s):
        for b in s["boxscore"]["players"]:
            b["statistics"][0]["athletes"] = []
    assert run(store, summary(empty))["status"] == "incomplete_box_score"
    assert not (store / "outcomes").exists()


def test_wrong_game_or_teams_is_an_integrity_failure(store):
    r = run(store, summary(lambda s: s["header"].update(id="401900000")))
    assert (r["status"], po.exit_code(r)) == ("game_mismatch", po.EXIT_INTEGRITY)
    other = record("T-60", game=GID)
    other["game"]["home_team_id"] = "3"
    other["record_sha256"] = snaps.content_sha256({k: v for k, v in other.items() if k != "record_sha256"})
    put(store, other)
    r = run(store)
    assert (r["status"], po.exit_code(r)) == ("integrity_failure", po.EXIT_INTEGRITY)


def test_tampered_prediction_record_halts_before_any_request(store):
    p = next((store / "predictions" / GID / "T-90").glob("*.json"))
    os.chmod(p, 0o644)
    rec = json.loads(p.read_text())
    rec["players"][0]["predictions"]["participation_probability"] = 0.1
    p.write_text(json.dumps(rec))
    calls = []
    r = po.collect(store, GID, lambda g: calls.append(g), clock=lambda: LATER)
    assert (r["status"], po.exit_code(r)) == ("integrity_failure", po.EXIT_INTEGRITY) and calls == []


def test_no_records_and_source_failures_write_nothing(tmp_path, store):
    assert run(tmp_path / "empty")["status"] == "no_prediction_records"
    def boom(g):
        raise ConnectionError("ESPN 503")
    r = po.collect(store, GID, boom, clock=lambda: LATER)
    assert (r["status"], po.exit_code(r)) == ("source_unavailable", po.EXIT_REFUSED)
    assert not (store / "outcomes").exists()


def test_duplicates_are_skipped_and_corrections_are_new_files(store):
    first = run(store)
    assert first["status"] == "ok"
    f = store / first["outcome_record"]
    original = f.read_bytes()
    dup = run(store, now=LATER + timedelta(hours=1))
    assert (dup["status"], po.exit_code(dup)) == ("duplicate_outcome_skipped", po.EXIT_DUPLICATE)
    def corrected(s):
        make_dnp(s)
        a = box_athletes(s, HOME)[0]
        names = s["boxscore"]["players"][[b["team"]["id"] for b in s["boxscore"]["players"]].index(HOME)]["statistics"][0]["names"]
        a["stats"][names.index("PTS")] = str(int(a["stats"][names.index("PTS")]) + 1)
    fix = run(store, summary(corrected), now=LATER + timedelta(hours=2))
    assert fix["status"] == "ok" and fix["supersedes"] == [f.name] and PLAYED in fix["changes"]
    assert f.read_bytes() == original and len(list((store / "outcomes" / GID).glob("*.json"))) == 2


def test_tampered_outcome_file_halts(store):
    r = run(store)
    f = store / r["outcome_record"]
    os.chmod(f, 0o644)
    o = json.loads(f.read_text())
    o["players"][PLAYED]["pts"] = 99
    f.write_text(json.dumps(o))
    r2 = run(store, summary(lambda s: (make_dnp(s), s["plays"].append({"wallclock": snaps.iso(END)}))),
             now=LATER + timedelta(hours=3))
    assert (r2["status"], po.exit_code(r2)) == ("integrity_failure", po.EXIT_INTEGRITY)


def test_cli_fixture_mode_and_usage(store, tmp_path, capsys):
    fx = tmp_path / "summary.json"
    fx.write_text(json.dumps({"retrieved_at": snaps.iso(LATER - timedelta(minutes=1)), "payload": summary(make_dnp)}))
    code = po.main(["collect", "--store", str(store), "--game-id", GID, "--summary-fixture", str(fx)], clock=lambda: LATER)
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["status"] == "ok" and out["exit_code"] == 0 and out["labels"]["played"] >= 1
    assert po.main(["collect", "--store", str(store), "--game-id", GID, "--summary-fixture", str(fx)],
                   clock=lambda: LATER) == po.EXIT_DUPLICATE
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        po.main(["collect", "--store", str(store), "--game-id", "abc"])
    assert e.value.code == 2


# --------------------------------------------------------------------------- actual tip-off evidence (8D.3D)

SCHED = datetime(2026, 10, 27, 2, 0, tzinfo=timezone.utc)                # the fixture's scheduled tip-off


def with_plays(*stamps):
    def m(s):
        make_dnp(s)
        s["plays"] = [{"id": str(i + 1), "wallclock": t if isinstance(t, str) else snaps.iso(t)} for i, t in enumerate(stamps)]
    return summary(m)


def evidence(payload, now=LATER):
    return po.tipoff_evidence(payload, snaps.iso(SCHED), wt.Fetched(payload, snaps.iso(now - timedelta(minutes=5))))


@pytest.mark.parametrize("first,end,status,reason", [
    (SCHED + timedelta(minutes=3), END, "verified", None),                                   # normal
    (SCHED - timedelta(minutes=12), END, "verified", None),                                  # early start
    (SCHED + timedelta(minutes=55), END + timedelta(minutes=50), "verified", None),          # delayed start
    (SCHED - timedelta(hours=3), END, "contradictory", "first_play_too_early"),
    (SCHED + timedelta(hours=7), SCHED + timedelta(hours=9), "contradictory", "first_play_too_late"),
    (SCHED + timedelta(minutes=5), SCHED + timedelta(minutes=40), "contradictory", "implausible_duration"),
])
def test_first_play_evidence(first, end, status, reason):
    ev = evidence(with_plays(first, end))
    assert (ev["status"], ev["reason"]) == (status, reason)
    assert ev["game_id"] == GID and ev["scheduled_tipoff_utc"] == snaps.iso(SCHED)
    assert ev["first_play_wallclock_utc"] == snaps.iso(first) and ev["source_payload_sha256"]


def test_out_of_order_plays_and_missing_wallclocks():
    ev = evidence(with_plays(SCHED + timedelta(minutes=40), SCHED + timedelta(minutes=2), END))
    assert ev["status"] == "contradictory" and "plays_out_of_order" in ev["reason"]
    assert ev["first_play_wallclock_utc"] == snaps.iso(SCHED + timedelta(minutes=2))          # the true minimum
    p = summary(make_dnp)
    p["plays"] = [{"id": "1"}]
    assert evidence(p)["status"] == "unavailable" and evidence(p)["first_play_wallclock_utc"] is None


def test_outcome_seals_the_evidence_and_refuses_unusable_clocks(store):
    r = run(store, with_plays(SCHED + timedelta(minutes=4), END))
    o = outcome(store, r)
    ev = o["sources"]["actual_tipoff"]
    assert po.verify_outcome(o) and ev["status"] == "verified"
    assert ev["source_payload_sha256"] == o["sources"]["summary"]["payload_sha256"]
    # no wall clock at all: no game end, so no outcome (the existing rule); malformed clock: refused
    assert run(store, summary(lambda s: (make_dnp(s), s.pop("plays"))))["status"] == "game_end_unknown"
    assert run(store, with_plays("yesterday", END))["status"] == "source_invalid"
