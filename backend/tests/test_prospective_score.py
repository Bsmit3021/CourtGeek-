"""Step 8D.3B task 4: prospective scorer. SYNTHETIC records and outcomes only (seeded); no real data."""
from __future__ import annotations

import json
import os
import shutil
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from backend.scripts import research_prospective_score as ps
from backend.services.research import pregame_inference as pi
from backend.services.research import prospective_protocol as pp
from backend.services.research import pregame_snapshots as snaps

PROTOCOL, PROTOCOL_SHA = ps.load_protocol()
FI = PROTOCOL["frozen_inputs"]
FREEZE = datetime(2026, 11, 10, 18, 20, tzinfo=timezone.utc)
START = datetime(2026, 11, 12, 0, 30, tzinfo=timezone.utc)
MU = {"minutes": (15, 35, 4.0), "pts": (5, 25, 3.0), "reb": (2, 10, 1.5), "ast": (1, 7, 1.0)}
Z80 = 1.2815515655446004


def iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def seal_block():
    b = {"schema_version": pi.WAREHOUSE_PROVENANCE_SCHEMA, "synthetic": True}
    b["provenance_sha256"] = snaps.content_sha256(b)
    return b


def make_record(gid, tip, players, window="T-90", *, created_delta=timedelta(minutes=85), **over):
    lead = pp.WINDOW_LEAD[window]
    cap, start = tip - lead, tip - lead + timedelta(minutes=2)
    rec = {"schema_version": pi.RECORD_SCHEMA, "label": "RESEARCH_ONLY", "synthetic": True,
           "game": {"game_id": gid, "home_team_id": "1", "away_team_id": "2", "scheduled_tipoff_utc": iso(tip),
                    "season_type": 2},
           "snapshot": {"window": window, "captured_at_utc": iso(cap), "sha256": f"{gid}{window}"},
           "timing": {"snapshot_captured_at_utc": iso(cap), "feature_cutoff_utc": iso(tip - timedelta(hours=6)),
                      "inference_started_at_utc": iso(start), "inference_completed_at_utc": iso(start + timedelta(seconds=1)),
                      "warehouse_release": {"generated_at_utc": iso(tip - timedelta(hours=14)),
                                            "available_at_utc": iso(tip - timedelta(hours=13))}},
           "timing_violations": [], "record_created_at_utc": iso(start + timedelta(seconds=2)),
           "inferred_at_utc": iso(start), "provenance": {"mode": "pregame", "authentic_pregame": True},
           "frozen_models": {"hashes": dict(FI["model_files_sha256"]), "model_hashes_match_protocol": True,
                             "input_names_match_schema": {"8c1": True}, "postgame_lag_matches": True},
           "interval_calibration": {"artifact_sha256": FI["interval_source_sha256"],
                                    "prospective_protocol_sha256": PROTOCOL_SHA, "method": pp.INTERVAL_METHOD},
           "warehouse_release": seal_block(), "players": players}
    for k, v in over.items():
        rec[k] = v
    return reseal(rec)


def reseal(rec):
    rec["record_sha256"] = snaps.content_sha256({k: v for k, v in rec.items() if k != "record_sha256"})
    return rec


def tipoff_ev(gid, sched, first, end, status="verified", reason=None):
    """Synthetic actual-tipoff evidence in the collector's format (sealed inside the outcome)."""
    return {"game_id": gid, "scheduled_tipoff_utc": iso(sched), "first_play_wallclock_utc": iso(first) if first else None,
            "first_play_id": "1" if first else None, "game_end_utc": iso(end) if first else None,
            "source_retrieved_at": iso(end + timedelta(hours=25)), "source_payload_sha256": gid,
            "status": status, "reason": reason}


def synthetic_labels(rng):
    """Seeded synthetic pregame-subgroup-labels-1 block, every level well populated."""
    rest = float(rng.choice([1.0, 2.0, 3.0]))
    mins = float(rng.uniform(5, 38))
    dnp = int(rng.choice([0, 0, 2, 5]))
    changed = float(rng.random() < 0.3)
    lab = {"back_to_back": "back_to_back" if rest < 1.5 else "rested", "low_minutes_l10": "low" if mins < 15 else "rotation",
           "dnp_l10": "0" if dnp == 0 else "1-3" if dnp <= 3 else "4+", "team_changed_l10": "changed" if changed else "same"}
    return {"schema": "pregame-subgroup-labels-1", "status": "assembled", "labels": lab,
            "values": {"rest_days": rest, "minutes_l10_mean": mins, "dnp_last_10_team_games": float(dnp),
                       "team_changed_l10": changed, "listed_last_10": 10.0, "appearances_l10": 10.0, "l10_window_reasons": []}}


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    os.chmod(path, 0o444)


class World:
    """Seeded synthetic slates. `lgbm_noise`/`b8_noise` set model quality; `bias` breaks calibration."""

    def __init__(self, root, *, days=45, games_per_day=2, players=45, seed=8036, lgbm_noise=0.3, b8_noise=1.5,
                 p_noise=0.02, b8_p_noise=0.15, bias=None, interval_scale=1.0, capture=1.0, windows=("T-90",),
                 labels="all", invalid_label=None, invalid_every=0, invalid_noise=None, bad_level=None):
        self.root, self.store = root, root / "store"
        rng = np.random.default_rng(seed)
        self.games = []
        for d in range(days):
            for g in range(games_per_day):
                gid = f"40{d:03d}{g:02d}"
                tip = START + timedelta(days=d, hours=g)
                self.games.append({"game_id": gid, "scheduled_tipoff_utc": iso(tip), "season_type": 2})
                if rng.random() >= capture:
                    continue
                ps_, outs = [], {}
                for i in range(players):
                    aid = f"{gid}{i:03d}"
                    # `invalid_every`: mark every nth player's `invalid_label` out of category, and (with
                    # `invalid_noise`) make its LightGBM predictions much worse, so a naive bucketing of
                    # the invalid metadata would read as a degraded subgroup.
                    spoiled = bool(invalid_every) and i % invalid_every == 0
                    p_true = float(rng.uniform(0.55, 0.98))
                    played = rng.random() < p_true
                    mu = {st: float(rng.uniform(lo, hi)) for st, (lo, hi, _) in MU.items()}
                    y = {st: max(0.0, round(mu[st] + rng.normal(0, MU[st][2]), 1)) for st in MU}
                    # a spoiled player's LightGBM error is `invalid_noise` x sigma, so it is worse than
                    # 8B (b8_noise x sigma) in ITS rows while the overall comparison stays better
                    sd = lambda st: (invalid_noise * MU[st][2]) if (spoiled and invalid_noise is not None) else lgbm_noise
                    lg_c = {pi.LGBM_NAMES[st]: mu[st] * (bias(mu[st]) if bias else 1) + rng.normal(0, sd(st))
                            for st in MU}
                    b8_c = {pi.BASELINE_NAMES[st]: mu[st] + rng.normal(0, b8_noise * MU[st][2]) for st in MU}
                    lp = float(np.clip(p_true + rng.normal(0, p_noise), 0.01, 0.99))
                    bp = float(np.clip(p_true + rng.normal(0, b8_p_noise), 0.01, 0.99))
                    intervals = {st: {"status": "predicted", "levels": {
                        lvl: {"lower": max(0.0, lg_c[pi.LGBM_NAMES[st]] - q * MU[st][2] * interval_scale),
                              "upper": lg_c[pi.LGBM_NAMES[st]] + q * MU[st][2] * interval_scale}
                        for lvl, q in (("0.5", 0.6745), ("0.8", Z80), ("0.9", 1.6449))}} for st in MU}
                    ps_.append({"athlete_id": aid, "team_id": "1" if i % 2 else "2", "status": "predicted",
                                "abstention_reasons": [], "source_status": {"espn_injury_status": None},
                                "predictions": {"participation_probability": lp, "conditional_on_playing": lg_c,
                                                "availability_adjusted": {ps.LGBM_UNCOND[st]: lp * lg_c[pi.LGBM_NAMES[st]] for st in MU}},
                                "baseline_8b": {"status": "predicted", "predictions": {
                                    "participation_probability": bp, "conditional_on_playing": b8_c,
                                    "availability_adjusted": {ps.B8_UNCOND[st]: bp * b8_c[pi.BASELINE_NAMES[st]] for st in MU}}},
                                "intervals_conditional": intervals,
                                "paired_eligible": {k: True for k in pi.PAIRED_ENDPOINTS},
                                **({"subgroup_labels": self._labels(rng, spoiled, invalid_label, bad_level)}
                                   if labels == "all" or (labels == "some" and i % 2) else {})})
                    outs[aid] = ({"label": "played", **{st: y[st] for st in MU}} if played else
                                 {"label": "dnp", **{st: None for st in MU}})
                recs = [make_record(gid, tip, ps_, w) for w in windows]
                for r in recs:
                    write(self.store / "predictions" / gid / r["snapshot"]["window"] / "r.json", r)
                self.outcome(gid, tip, outs, [r["record_sha256"] for r in recs])
        self.eligible = root / "eligible.json"
        self.eligible.write_text(json.dumps(self.games))
        self.as_of = START + timedelta(days=days + 2)

    #: the level every NON-spoiled player is forced onto, so the spoiled group forms a pure bucket
    SAFE_LEVEL = {"back_to_back": "rested", "low_minutes_l10": "rotation", "dnp_l10": "0", "team_changed_l10": "same"}

    @classmethod
    def _labels(cls, rng, spoiled, invalid_label, bad_level):
        block = synthetic_labels(rng)
        if invalid_label:
            block["labels"][invalid_label] = (bad_level or "lots") if spoiled else cls.SAFE_LEVEL[invalid_label]
        return block

    def outcome(self, gid, tip, labels, shas, finalized=None, tipoff=None):
        end = tip + timedelta(hours=2, minutes=30)
        fin = finalized or end + timedelta(hours=25)
        ev = tipoff if tipoff is not None else tipoff_ev(gid, tip, tip + timedelta(minutes=2), end)
        o = pp.outcome_record(gid, iso(end), fin, labels, shas, {"summary": {"payload_sha256": gid}, "actual_tipoff": ev})
        write(self.store / "outcomes" / gid / f"{fin:%Y%m%dT%H%M%SZ}.json", o)

    def args(self, mode, as_of=None, out=None):
        a = [mode, "--store", str(self.store), "--eligible-games", str(self.eligible), "--freeze-utc", iso(FREEZE),
             "--as-of", iso(as_of or self.as_of)]
        return a + (["--out", str(out)] if out else [])


def run(world, mode, capsys, **kw):
    code = ps.main(world.args(mode, **kw))
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture(scope="module")
def go_world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("go"))


def test_full_sample_analysis_runs_once_and_is_go(go_world, capsys, tmp_path):
    code, r = run(go_world, "status", capsys)
    assert code == 0 and r["analysis_due"] and r["sample_met"] and r["scored_primary_rows"] >= 4000
    assert r["capture_rate"] == 1.0 and r["days_observed"] >= 42
    out = tmp_path / "a1"
    code, r = run(go_world, "analyze", capsys, out=out)
    # every metric, gate and all seven decision subgroups evaluated: GO (T-30 window is diagnostic only)
    assert code == 0 and r["verdict"] == "GO", r
    f = Path(r["analysis"])
    doc = json.loads(f.read_text())
    sc = doc["decision"]["subgroup_completeness"]
    assert doc["decision"]["protocol_decide_verdict"] == "GO" and sc["missing"] == []
    assert sc["diagnostic_only"] == ["window (T-90, T-30)"] and len(sc["evaluated"]) == 7
    m = doc["metrics"]
    assert m["participation"]["log_loss_difference"]["state"] == "better"
    assert all(m["unconditional"][st]["rmse_difference"]["state"] == "better" for st in pp.STATS)
    assert all(m["unconditional"][st]["lightgbm"]["decile_gap"] <= 0.10 for st in pp.STATS)
    assert all(abs(m["intervals"][st]["levels"]["0.8"]["coverage"] - 0.8) <= 0.03 for st in pp.STATS)
    assert set(m["conditional"]) == set(pp.STATS) and m["conditional"]["minutes"]["primary"] == "mae"
    assert doc["decision"]["gates"] == {k: True for k in doc["decision"]["gates"]}
    code, r = run(go_world, "analyze", capsys, out=out)                     # one permitted analysis
    assert (code, r["status"]) == (ps.EXIT_ALREADY, "analysis_already_run")
    # deterministic: the same frozen inputs give the same analysis
    code, r2 = run(go_world, "analyze", capsys, out=tmp_path / "a2")
    assert json.loads(Path(r2["analysis"]).read_text())["analysis_sha256"] == doc["analysis_sha256"]


def test_status_never_exposes_accuracy_and_early_analysis_is_refused(go_world, capsys, tmp_path):
    early = START + timedelta(days=20)
    code, r = run(go_world, "status", capsys, as_of=early)
    assert code == 0 and not r["analysis_due"] and r["days_observed"] < 42
    text = json.dumps(r)
    for word in ("rmse", "log_loss", "decile", "coverage", "brier", "auc", "verdict"):
        assert word not in text.lower()
    code, r = run(go_world, "analyze", capsys, as_of=early, out=tmp_path / "early")
    assert (code, r["status"]) == (ps.EXIT_REFUSED, "analysis_not_authorized")
    assert not (tmp_path / "early").exists()


def test_hard_stop_allows_one_analysis_but_at_best_inconclusive(tmp_path, capsys):
    w = World(tmp_path, days=86, games_per_day=1, players=20)
    code, r = run(w, "status", capsys)
    assert r["scored_primary_rows"] < 4000 and r["hard_stop_reached"] and r["analysis_due"]
    code, r = run(w, "analyze", capsys)
    assert code == 0 and r["verdict"] == "INCONCLUSIVE" and "sample target not met" in r["reasons"]


def test_worse_challenger_is_no_go(tmp_path, capsys):
    w = World(tmp_path, lgbm_noise=8.0, b8_noise=0.05, p_noise=0.2, b8_p_noise=0.01)
    code, r = run(w, "analyze", capsys)
    assert r["verdict"] == "NO_GO" and any("worse" in x for x in r["reasons"])


def test_decile_gap_and_interval_coverage_failures_are_inconclusive(tmp_path, capsys):
    w = World(tmp_path / "gap", bias=lambda mu: 1.25 if mu > 12 else 1.0, lgbm_noise=0.1, b8_noise=4.0)
    _, r = run(w, "analyze", capsys)
    assert r["verdict"] != "GO" and any("decile gap" in x for x in r["reasons"])
    w = World(tmp_path / "cov", interval_scale=0.6)
    _, r = run(w, "analyze", capsys)
    assert r["verdict"] == "INCONCLUSIVE" and any("80% coverage" in x for x in r["reasons"])


def test_low_capture_fails_the_gate(tmp_path, capsys):
    w = World(tmp_path, capture=0.85, days=60)
    _, s = run(w, "status", capsys)
    assert s["capture_rate"] < 0.95 and any("capture_rate" in a for a in s["alerts"])
    _, r = run(w, "analyze", capsys)
    assert r["verdict"] == "NO_GO" and "capture_rate_at_least_0.95" in r["reasons"]


def _small(tmp_path, **kw):
    return World(tmp_path, days=3, games_per_day=1, players=6, **kw)


def _replace(w, gid, window, mutate):
    f = next((w.store / "predictions" / gid / window).glob("*.json"))
    rec = json.loads(f.read_text())
    mutate(rec)
    os.chmod(f, 0o644)
    f.write_text(json.dumps(rec))


def test_timing_violation_halts(tmp_path, capsys):
    w = _small(tmp_path)
    gid = w.games[0]["game_id"]
    def late(rec):
        rec["record_created_at_utc"] = rec["game"]["scheduled_tipoff_utc"]
        reseal(rec)
    _replace(w, gid, "T-90", late)
    code, s = run(w, "status", capsys)
    assert code == ps.EXIT_INTEGRITY and s["status"] == "halt" and s["records"]["timing_violations"]
    code, r = run(w, "analyze", capsys)
    assert (code, r["status"]) == (ps.EXIT_INTEGRITY, "halt")


@pytest.mark.parametrize("mutate", [
    lambda rec: (rec["frozen_models"]["hashes"].update({next(iter(FI["model_files_sha256"])): "0" * 64}), reseal(rec)),
    lambda rec: (rec["interval_calibration"].update(artifact_sha256="0" * 64), reseal(rec)),
    lambda rec: (rec["frozen_models"]["input_names_match_schema"].update({"8c1": False}), reseal(rec)),
    lambda rec: rec["players"][0]["predictions"].update(participation_probability=0.5),     # tampered, not resealed
])
def test_hash_and_integrity_mismatches_halt(tmp_path, capsys, mutate):
    w = _small(tmp_path)
    _replace(w, w.games[0]["game_id"], "T-90", mutate)
    code, s = run(w, "status", capsys)
    assert code == ps.EXIT_INTEGRITY and s["records"]["hash_mismatches"]


def test_older_schemas_are_excluded_and_count_as_not_captured(tmp_path, capsys):
    w = _small(tmp_path)
    gid = w.games[0]["game_id"]
    def legacy(rec):
        rec["schema_version"] = "pregame-prediction-4"
        rec.pop("warehouse_release")
        reseal(rec)
    _replace(w, gid, "T-90", legacy)
    code, s = run(w, "status", capsys)
    assert code == 0 and s["records"]["excluded"] == {"schema_pregame-prediction-4": 1}
    assert s["captured_primary_windows"] == len(w.games) - 1 and not s["records"]["hash_mismatches"]


def test_windows_are_never_double_counted_and_duplicates_are_reported(tmp_path, capsys):
    w = _small(tmp_path, windows=("T-90", "T-30"))
    _, s = run(w, "status", capsys)
    assert s["scored_primary_rows"] == 3 * 6                       # T-90 only; T-30 never adds rows
    gid = w.games[0]["game_id"]
    first = json.loads(next((w.store / "predictions" / gid / "T-90").glob("*.json")).read_text())
    dup = make_record(gid, snaps.parse_time(first["game"]["scheduled_tipoff_utc"]), first["players"])
    dup["snapshot"]["sha256"] = "other"
    dup["record_created_at_utc"] = iso(snaps.parse_time(first["record_created_at_utc"]) + timedelta(seconds=30))
    reseal(dup)
    write(w.store / "predictions" / gid / "T-90" / "z.json", dup)
    _, s2 = run(w, "status", capsys)
    assert s2["records"]["duplicate_windows"] == [f"{gid}/T-90"] and s2["scored_primary_rows"] == s["scored_primary_rows"]


def test_outcome_labels_missing_stats_and_corrections(tmp_path, capsys):
    w = _small(tmp_path)
    g0, g1 = w.games[0], w.games[1]
    rec = json.loads(next((w.store / "predictions" / g0["game_id"] / "T-90").glob("*.json")).read_text())
    a = [p["athlete_id"] for p in rec["players"]]
    labels = {a[0]: {"label": "played", "minutes": 30.0, "pts": None, "reb": 5.0, "ast": 2.0},   # missing PTS
              a[1]: {"label": "dnp", "minutes": None, "pts": None, "reb": None, "ast": None},
              a[2]: {"label": "unknown", "minutes": None, "pts": None, "reb": None, "ast": None},
              **{x: {"label": "played", "minutes": 20.0, "pts": 10.0, "reb": 4.0, "ast": 3.0} for x in a[3:]}}
    tip = snaps.parse_time(g0["scheduled_tipoff_utc"])
    w.outcome(g0["game_id"], tip, labels, [rec["record_sha256"]], finalized=tip + timedelta(days=2))
    _, s = run(w, "status", capsys)
    assert s["outcomes"]["corrections"][g0["game_id"]]["files"] == 2
    assert s["exclusions"]["outcome_unknown"] == 1
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA)
    rows, _ = ps.rows(op["_internal"]["records"], op["_internal"]["outcomes"], op["_internal"]["games"], "T-90")
    m = ps.metrics(rows)
    assert m["unconditional"]["pts"]["missing_statistic_excluded"] == 1             # never scored as 0
    assert m["unconditional"]["reb"]["n"] == len(rows)                                # the DNP scores 0
    # an outcome that does not reference the record is not used
    rec1 = json.loads(next((w.store / "predictions" / g1["game_id"] / "T-90").glob("*.json")).read_text())
    w.outcome(g1["game_id"], snaps.parse_time(g1["scheduled_tipoff_utc"]), {}, ["f" * 64],
              finalized=snaps.parse_time(g1["scheduled_tipoff_utc"]) + timedelta(days=3))
    _, s = run(w, "status", capsys)
    assert s["exclusions"]["outcome_does_not_reference_record"] == len(rec1["players"])


def test_unpaired_baseline_fails_the_population_gate(tmp_path, capsys):
    w = _small(tmp_path)
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA)
    rows, _ = ps.rows(op["_internal"]["records"], op["_internal"]["outcomes"], op["_internal"]["games"], "T-90")
    rows[0]["player"]["baseline_8b"]["predictions"]["availability_adjusted"].pop(ps.B8_UNCOND["pts"])
    m = ps.metrics(rows)
    assert any(f.startswith("pts:") for f in m["paired_population_failures"]) and "pts" not in m["unconditional"]


def test_tampered_protocol_refused_and_real_protocol_unchanged(tmp_path, capsys):
    d = tmp_path / "proto"
    d.mkdir()
    (d / "protocol.json").write_text((ps.PROTOCOL_DIR / "protocol.json").read_text().replace("4000", "40"))
    (d / "PROTOCOL_SHA256").write_text(PROTOCOL_SHA + "\n")
    w = _small(tmp_path / "w")
    assert ps.main(w.args("status"), protocol_dir=d) == ps.EXIT_INTEGRITY
    capsys.readouterr()
    assert PROTOCOL_SHA == "bb277d3b6c9b3876116e16687499b7e9b3fd59bb988ba385caa8f3142431ad7e"


def test_usage_errors(tmp_path):
    with pytest.raises(SystemExit) as e:
        ps.main(["analyze", "--store", "s"])
    assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        ps.main(["status", "--store", "s", "--eligible-games", "e", "--freeze-utc", "x", "--as-of", "y"])
    assert e.value.code == 2


# --------------------------------------------------------------------------- actual tip-off timing (8D.3D)

def _one(tmp_path):
    w = _small(tmp_path)
    g = w.games[0]
    f = next((w.store / "predictions" / g["game_id"] / "T-90").glob("*.json"))
    return w, g, json.loads(f.read_text()), snaps.parse_time(g["scheduled_tipoff_utc"])


def _check(rec, ev):
    o = {"sources": {"summary": {"payload_sha256": rec["game"]["game_id"]}, "actual_tipoff": ev}}
    return ps.tipoff_check(rec, o)


def test_tipoff_rules(tmp_path):
    _, g, rec, tip = _one(tmp_path)
    gid, end = g["game_id"], tip + timedelta(hours=2, minutes=30)
    created = snaps.parse_time(rec["record_created_at_utc"])                 # 88 min before scheduled
    ok = _check(rec, tipoff_ev(gid, tip, tip + timedelta(minutes=3), end))
    assert ok["ok"] and snaps.parse_time(ok["actual_tipoff_utc"]) == tip and ok["flags"] == []
    # early start before the record was created: a timing failure, excluded (never back-qualified)
    early = _check(rec, tipoff_ev(gid, tip, created - timedelta(minutes=1), end))
    assert (early["ok"], early["reason"]) == (False, "created_after_actual_tipoff") and "early_start" in early["flags"]
    # early start after creation: still valid, actual tip-off is the first play
    fine = _check(rec, tipoff_ev(gid, tip, created + timedelta(minutes=5), end))
    assert fine["ok"] and snaps.parse_time(fine["actual_tipoff_utc"]) == snaps.parse_time(iso(created + timedelta(minutes=5)))
    # delayed start: the earlier (scheduled) time still governs
    late = _check(rec, tipoff_ev(gid, tip, tip + timedelta(minutes=45), end))
    assert late["ok"] and snaps.parse_time(late["actual_tipoff_utc"]) == tip
    # no wall clock anywhere: scheduled time, as protocol-1 allows, explicitly flagged
    fb = _check(rec, tipoff_ev(gid, tip, None, end, status="unavailable", reason="no_play_wallclock"))
    assert fb["ok"] and fb["flags"] == ["fallback_scheduled"]


@pytest.mark.parametrize("make,reason", [
    (lambda gid, t, e: None, "actual_tipoff_evidence_missing"),
    (lambda gid, t, e: {**tipoff_ev(gid, t, t, e), "game_id": "999"}, "actual_tipoff_evidence_invalid"),
    (lambda gid, t, e: {**tipoff_ev(gid, t, t, e), "source_payload_sha256": "other"}, "actual_tipoff_evidence_invalid"),
    (lambda gid, t, e: {**tipoff_ev(gid, t, t, e), "first_play_wallclock_utc": "soon"}, "actual_tipoff_evidence_invalid"),
    (lambda gid, t, e: {**tipoff_ev(gid, t, None, e), "status": "verified"}, "actual_tipoff_evidence_invalid"),
    (lambda gid, t, e: {**tipoff_ev(gid, t, t, e), "status": "maybe"}, "actual_tipoff_evidence_invalid"),
    (lambda gid, t, e: tipoff_ev(gid, t, t - timedelta(hours=3), e, "contradictory", "first_play_too_early"),
     "actual_tipoff_contradictory"),
    (lambda gid, t, e: tipoff_ev(gid, t + timedelta(days=1), t + timedelta(days=1), e + timedelta(days=1)), "game_rescheduled"),
])
def test_missing_invalid_contradictory_and_rescheduled_evidence_excludes(tmp_path, make, reason):
    _, g, rec, tip = _one(tmp_path)
    r = _check(rec, make(g["game_id"], tip, tip + timedelta(hours=2, minutes=30)))
    assert (r["ok"], r["reason"]) == (False, reason)


def test_small_schedule_change_is_flagged_and_uses_the_earlier_time(tmp_path):
    _, g, rec, tip = _one(tmp_path)
    moved = tip + timedelta(minutes=30)
    r = _check(rec, tipoff_ev(g["game_id"], moved, moved + timedelta(minutes=2), moved + timedelta(hours=2)))
    assert r["ok"] and r["flags"] == ["schedule_changed"] and snaps.parse_time(r["actual_tipoff_utc"]) == tip


def test_scorer_excludes_and_reports_without_touching_records(tmp_path, capsys):
    w, g, rec, tip = _one(tmp_path)
    created = snaps.parse_time(rec["record_created_at_utc"])
    end = tip + timedelta(hours=2, minutes=30)
    w.outcome(g["game_id"], tip, {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 9.0, "reb": 3.0, "ast": 1.0}
                                  for p in rec["players"]}, [rec["record_sha256"]], finalized=end + timedelta(days=2),
              tipoff=tipoff_ev(g["game_id"], tip, created - timedelta(minutes=2), end))
    before = {f: f.read_bytes() for f in (w.store / "predictions").rglob("*.json")}
    code, s = run(w, "status", capsys)
    assert code == 0 and s["actual_tipoff"]["excluded"] == {"created_after_actual_tipoff": [g["game_id"]]}
    assert s["actual_tipoff"]["flags"]["early_start"] == [g["game_id"]]
    assert s["exclusions"]["created_after_actual_tipoff"] == len(rec["players"])
    assert any(a.startswith("actual_tipoff:created_after_actual_tipoff") for a in s["alerts"])
    assert s["scored_primary_rows"] == 2 * len(rec["players"])                 # the other two games still score
    assert {f: f.read_bytes() for f in (w.store / "predictions").rglob("*.json")} == before
    for word in ("rmse", "log_loss", "decile", "brier", "verdict"):
        assert word not in json.dumps(s).lower()



# --------------------------------------------------------------------------- subgroup-completeness guard

def _m(evaluated):
    return {"subgroups": {"evaluated": evaluated}}


ALL = {"home": list(pp.STATS), "season_type": list(pp.STATS), "espn_injury_status": list(pp.STATS)}


def test_completeness_reads_the_protocol_list_and_fails_closed():
    sc = ps.subgroup_completeness(PROTOCOL, _m(ALL))
    assert sc["required"] == PROTOCOL["subgroups"]["groups"] and len(sc["required"]) == 8
    assert sc["missing"] == list(ps.SUBGROUPS_UNAVAILABLE) and sc["diagnostic_only"] == ["window (T-90, T-30)"]
    # a group computed for only some stats is not evaluated
    partial = {**ALL, "home": ["pts", "reb"]}
    assert "home/away" in ps.subgroup_completeness(PROTOCOL, _m(partial))["missing"]
    # a protocol subgroup the scorer has never heard of is missing, not ignored
    odd = {**PROTOCOL, "subgroups": {**PROTOCOL["subgroups"], "groups": PROTOCOL["subgroups"]["groups"] + ["new group"]}}
    assert "new group" in ps.subgroup_completeness(odd, _m(ALL))["missing"]
    assert ps.subgroup_completeness(PROTOCOL, {})["missing"] == [g for g in PROTOCOL["subgroups"]["groups"]
                                                                 if not g.startswith("window")]


@pytest.mark.parametrize("base,expected,reasons_tail", [
    ({"verdict": "GO", "reasons": []}, "INCONCLUSIVE", None),
    ({"verdict": "NO_GO", "reasons": ["pts RMSE worse"]}, "NO_GO", ["pts RMSE worse"]),
    ({"verdict": "INCONCLUSIVE", "reasons": ["sample target not met"]}, "INCONCLUSIVE", None),
])
def test_guard_never_upgrades_and_never_hides(base, expected, reasons_tail):
    d = ps.guarded_decision(base, ps.subgroup_completeness(PROTOCOL, _m(ALL)))
    assert d["verdict"] == expected and d["protocol_decide_verdict"] == base["verdict"]
    missing = [f"subgroup '{g}' not evaluated" for g in ps.SUBGROUPS_UNAVAILABLE]
    if expected == "NO_GO":
        assert d["reasons"] == reasons_tail                     # NO_GO reasons untouched, missing still reported
        assert d["subgroup_completeness"]["missing"] == list(ps.SUBGROUPS_UNAVAILABLE)
    elif base["verdict"] == "GO":
        assert d["reasons"] == missing
    else:
        assert d["reasons"] == base["reasons"] + missing


def test_go_survives_only_when_every_required_subgroup_is_evaluated(monkeypatch):
    full = {**ALL, **{ps.PROTOCOL_SUBGROUPS[name]: list(pp.STATS) for name in ps.LABEL_SUBGROUPS}}
    d = ps.guarded_decision({"verdict": "GO", "reasons": []}, ps.subgroup_completeness(PROTOCOL, _m(full)))
    assert d["verdict"] == "GO" and d["subgroup_completeness"]["missing"] == []
    one_short = {k: v for k, v in full.items() if k != "team_changed_l10"}
    d = ps.guarded_decision({"verdict": "GO", "reasons": []}, ps.subgroup_completeness(PROTOCOL, _m(one_short)))
    assert d["verdict"] == "INCONCLUSIVE" and d["reasons"] == ["subgroup 'team changed in last 10' not evaluated"]


def test_injury_levels_follow_the_protocol_buckets():
    assert [ps.injury_level(x) for x in (None, "Day-To-Day", "Questionable", "Doubtful", "Out")] == \
        ["none", "Day-To-Day", "Questionable/Doubtful", "Questionable/Doubtful", "Out"]
    assert ps.injury_level("Suspension") == "unmapped:Suspension"


def test_integrity_halt_still_precedes_any_decision(tmp_path, capsys):
    w = _small(tmp_path)
    def late(rec):
        rec["record_created_at_utc"] = rec["game"]["scheduled_tipoff_utc"]
        reseal(rec)
    _replace(w, w.games[0]["game_id"], "T-90", late)
    code, r = run(w, "analyze", capsys)
    assert (code, r["status"]) == (ps.EXIT_INTEGRITY, "halt") and "verdict" not in r



# --------------------------------------------------------------------------- recorded subgroup labels (task 2)

@pytest.fixture(scope="module")
def unlabelled_world(tmp_path_factory):
    return World(tmp_path_factory.mktemp("nolab"), labels="none")


def test_records_without_labels_cannot_reach_go(unlabelled_world, capsys, tmp_path):
    code, r = run(unlabelled_world, "analyze", capsys, out=tmp_path / "a")
    assert r["verdict"] == "INCONCLUSIVE" and r["reasons"] == [f"subgroup '{g}' not evaluated" for g in ps.LABEL_SUBGROUPS]
    doc = json.loads(Path(r["analysis"]).read_text())
    why = doc["decision"]["subgroup_completeness"]["why_missing"]
    assert all("rows without the label" in why[g][0] for g in ps.LABEL_SUBGROUPS)


def test_partially_labelled_population_is_not_evaluated(tmp_path, capsys):
    w = World(tmp_path, labels="some")
    _, r = run(w, "analyze", capsys)
    assert r["verdict"] == "INCONCLUSIVE" and all(f"subgroup '{g}' not evaluated" in r["reasons"] for g in ps.LABEL_SUBGROUPS)


def test_underpowered_labels_do_not_count_as_evaluated(tmp_path):
    w = _small(tmp_path)                                                     # labelled, but only 18 rows
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA)
    rows_, _ = ps.rows(op["_internal"]["records"], op["_internal"]["outcomes"], op["_internal"]["games"], "T-90")
    m = ps.metrics(rows_)
    assert all(m["subgroups"]["evaluated"][k] == [] for k in m["subgroups"]["evaluated"])
    assert all("no level reaches n=200" in m["subgroups"]["not_evaluated_because"][k][0]
               for k in ("back_to_back", "low_minutes_l10", "dnp_l10", "team_changed_l10"))
    sc = ps.subgroup_completeness(PROTOCOL, m)
    assert sc["evaluated"] == [] and len(sc["missing"]) == 7                 # present but underpowered: never proof
    d = ps.guarded_decision({"verdict": "GO", "reasons": []}, sc)
    assert d["verdict"] == "INCONCLUSIVE"


def test_label_reader_is_strict():
    ok = {"subgroup_labels": {"schema": "pregame-subgroup-labels-1", "status": "assembled",
                              "labels": {"dnp_l10": "1-3", "team_changed_l10": "indeterminate"}}}
    assert ps.label_of(ok, "dnp_l10") == "1-3" and ps.label_of(ok, "team_changed_l10") == "indeterminate"
    assert ps.label_of(ok, "back_to_back") == ps.MISSING_LABEL
    for bad in ({}, {"subgroup_labels": {"schema": "other", "status": "assembled", "labels": {"dnp_l10": "0"}}},
                {"subgroup_labels": {"schema": "pregame-subgroup-labels-1", "status": "not_assembled"}},
                {"subgroup_labels": {"schema": "pregame-subgroup-labels-1", "status": "assembled", "labels": {"dnp_l10": ""}}}):
        assert ps.label_of(bad, "dnp_l10") == ps.MISSING_LABEL


# --------------------------------------------------------------------------- dual-stream task 3: Stream B / Stream A


def _legacy_rows(records, outcomes, games, window):
    """The single-step rows() exactly as it was before the split (frozen reference for population equality)."""
    out, why = [], {}
    for (gid, w), rec in sorted(records.items()):
        if w != window or gid not in games:
            continue
        o = outcomes.get(gid)
        if o is None:
            why["outcome_pending"] = why.get("outcome_pending", 0) + len(rec["players"]); continue
        if rec["record_sha256"] not in o["prediction_record_sha256"]:
            k = "outcome_does_not_reference_record"; why[k] = why.get(k, 0) + len(rec["players"]); continue
        tc = ps.tipoff_check(rec, o)
        if not tc["ok"]:
            why[tc["reason"]] = why.get(tc["reason"], 0) + len(rec["players"]); continue
        for p in rec["players"]:
            ol = o["players"].get(str(p["athlete_id"]))
            ok, reason = pp.candidate_eligible(p, rec, [], ol["label"] if ol else "unknown")
            if not ok:
                why[reason] = why.get(reason, 0) + 1; continue
            out.append({"game_id": gid, "athlete_id": str(p["athlete_id"]), "window": w, "player": p, "outcome": ol,
                        "home": p["team_id"] == rec["game"]["home_team_id"],
                        "season_type": ps.ELIGIBLE_SEASON_TYPES.get(int(rec["game"].get("season_type") or 0), "other"),
                        "injury": ps.injury_level((p.get("source_status") or {}).get("espn_injury_status"))})
    return out, why


VALUE_KEYS = {"predictions", "baseline_8b", "intervals_conditional", "availability_adjusted", "conditional_on_playing",
              "participation_probability", "minutes", "pts", "reb", "ast", "values", "rest_days", "minutes_l10_mean"}


def _keys_in(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _keys_in(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys_in(v)


@pytest.fixture
def mixed_world(tmp_path):
    """Small world with one exclusion of every kind the population rules know."""
    w = World(tmp_path, days=5, games_per_day=1, players=6, windows=("T-90", "T-30"), labels="some")
    g = [x["game_id"] for x in w.games]
    tip = lambda i: snaps.parse_time(w.games[i]["scheduled_tipoff_utc"])
    rec = lambda i: json.loads(next((w.store / "predictions" / g[i] / "T-90").glob("*.json")).read_text())
    # game 0: unknown label + an abstained player (abstention is sealed, so reseal a fresh record set)
    def abstain(r):
        r["players"][1]["status"] = "abstained"
        reseal(r)
    _replace(w, g[0], "T-90", abstain)
    r0 = rec(0)
    shas0 = [r0["record_sha256"], json.loads(next((w.store / "predictions" / g[0] / "T-30").glob("*.json")).read_text())["record_sha256"]]
    labels0 = {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 9.0, "reb": 3.0, "ast": 2.0} for p in r0["players"]}
    labels0[r0["players"][0]["athlete_id"]]["label"] = "unknown"
    w.outcome(g[0], tip(0), labels0, shas0, finalized=tip(0) + timedelta(days=2))
    # game 1: outcome does not reference the record
    w.outcome(g[1], tip(1), {}, ["f" * 64], finalized=tip(1) + timedelta(days=2))
    # game 2: the game started before the record was created (timing violation at actual tip-off)
    r2 = rec(2)
    early = snaps.parse_time(r2["record_created_at_utc"]) - timedelta(minutes=1)
    w.outcome(g[2], tip(2), {p["athlete_id"]: {"label": "played", "minutes": 1.0, "pts": 1.0, "reb": 1.0, "ast": 1.0}
                             for p in r2["players"]}, [r2["record_sha256"]], finalized=tip(2) + timedelta(days=2),
              tipoff=tipoff_ev(g[2], tip(2), early, tip(2) + timedelta(hours=2)))
    # game 4: outcome still pending
    for f in (w.store / "outcomes" / g[4]).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()
    return w


def test_stream_b_observations_carry_no_prediction_or_outcome_values(mixed_world):
    op = ps.operational(mixed_world.store, mixed_world.eligible, FREEZE, mixed_world.as_of, PROTOCOL, PROTOCOL_SHA)
    for window in ("T-90", "T-30"):
        ob = ps.observations(op["_internal"]["records"], op["_internal"]["outcomes"], op["_internal"]["games"], window)
        assert ob["admissible"] and ob["excluded"]
        for o in ob["admissible"]:
            assert tuple(o) == ps.OBSERVATION_FIELDS and o["eligibility"] == "eligible"
            assert o["participation"] in ("played", "dnp") and o["protocol_sha256"] == PROTOCOL_SHA
            assert o["record_sha256"] and o["outcome_sha256"] and o["warehouse_provenance_sha256"]
            # the pairing block keys ARE endpoint names; every leaf is a state word, never a number
            assert set(o["pairing"]) == set(pi.PAIRED_ENDPOINTS)
            assert set(o["pairing"].values()) <= set(ps.PAIRING_OK + ps.PAIRING_FAIL)
        stripped = {**ob, "admissible": [{k: v for k, v in o.items() if k != "pairing"} for o in ob["admissible"]]}
        assert not VALUE_KEYS & set(_keys_in(stripped)), VALUE_KEYS & set(_keys_in(stripped))
    public = {k: v for k, v in op.items() if k != "_internal"}
    pairing = public["integrity"]["paired_population"]
    # the pairing diagnostics are keyed by endpoint name; their leaves are counts and state words only
    assert set(pairing["endpoints"]) == set(pi.PAIRED_ENDPOINTS)
    for e in pairing["endpoints"].values():
        assert set(e["failures"]) <= set(ps.PAIRING_FAIL)
        assert all(isinstance(v, int) for k, v in e.items() if k != "failures" and not isinstance(v, bool))
    strip = lambda d: {k: v for k, v in d.items() if k not in ("endpoints", "affected_keys")}
    public["integrity"] = {**public["integrity"], "paired_population": strip(pairing),
                           "paired_population_scored": strip(public["integrity"]["paired_population_scored"])}
    assert not VALUE_KEYS & set(_keys_in(public))


def test_both_streams_agree_on_keys_and_reproduce_the_former_population(mixed_world):
    op = ps.operational(mixed_world.store, mixed_world.eligible, FREEZE, mixed_world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op["_internal"]
    for window in ("T-90", "T-30"):
        ob = ps.observations(i["records"], i["outcomes"], i["games"], window)
        acc = ps.accuracy_rows(ob["admissible"], i["records"], i["outcomes"])
        legacy, legacy_why = _legacy_rows(i["records"], i["outcomes"], i["games"], window)
        assert [ps.observation_key(o) for o in ob["admissible"]] == [(r["game_id"], r["athlete_id"], r["window"]) for r in acc]
        assert acc == legacy and ob["exclusions"] == legacy_why          # identical rows, order and exclusions
        # every key is admitted or excluded exactly once
        all_keys = [ps.observation_key(o) for o in ob["admissible"]] + [ps.observation_key(o) for o in ob["excluded"]]
        assert len(all_keys) == len(set(all_keys))
    ex = op["exclusions"]
    assert ex["outcome_unknown"] == 1 and ex["abstained"] == 1 and ex["outcome_pending"] == 6
    assert ex["outcome_does_not_reference_record"] == 6 and ex["created_after_actual_tipoff"] == 6
    assert op["scored_primary_rows"] == len(i["observations"]["T-90"]["admissible"])


def test_stream_a_receives_only_admissible_observations(mixed_world):
    op = ps.operational(mixed_world.store, mixed_world.eligible, FREEZE, mixed_world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op["_internal"]
    adm = i["observations"]["T-90"]["admissible"]
    excluded = {ps.observation_key(o) for o in i["observations"]["T-90"]["excluded"]}
    acc = ps.accuracy_rows(adm[:3], i["records"], i["outcomes"])
    assert [(r["game_id"], r["athlete_id"], r["window"]) for r in acc] == [ps.observation_key(o) for o in adm[:3]]
    full = ps.accuracy_rows(adm, i["records"], i["outcomes"])
    assert not {(r["game_id"], r["athlete_id"], r["window"]) for r in full} & excluded
    # a key no longer bound to the record / outcome Stream B admitted is an integrity failure, not re-selected
    for field in ("record_sha256", "outcome_sha256"):
        with pytest.raises(ps.Refused) as exc:
            ps.accuracy_rows([{**adm[0], field: "0" * 64}], i["records"], i["outcomes"])
        assert exc.value.code == ps.EXIT_INTEGRITY


def test_status_reports_missing_and_invalid_subgroup_labels_without_metrics(mixed_world, capsys):
    code, s = run(mixed_world, "status", capsys)
    assert code == 0 and s["status"] == "ok" and "_internal" not in s
    sl = s["integrity"]["subgroup_labels"]
    assert sl["observations_missing"] > 0 and sl["observations_present"] > 0
    assert sl["observations_missing"] + sl["observations_present"] == s["scored_primary_rows"]
    assert set(sl["missing_by_label"]) == set(ps.LABEL_LEVELS)
    assert any(a.startswith("subgroup_labels_missing:") for a in s["alerts"])
    oa = s["integrity"]["outcome_availability"]
    g = [x["game_id"] for x in mixed_world.games]
    assert oa["pending"] == [g[4]] and oa["not_referencing_record"] == [g[1]]
    assert s["integrity"]["missing_predictions"]["abstained_players"] == 1
    text = json.dumps(s).lower()
    for word in ("rmse", "mae", "log_loss", "decile", "coverage", "brier", "auc", "verdict", "accuracy"):
        assert word not in text, word
    # an invalid level is reported by Stream B (scoring itself is unchanged)
    def bad(r):
        r["players"][2].setdefault("subgroup_labels", synthetic_labels(np.random.default_rng(1)))
        r["players"][2]["subgroup_labels"]["labels"]["dnp_l10"] = "lots"
        reseal(r)
    _replace(mixed_world, g[3], "T-90", bad)
    # the outcome references the old record hash; re-point it so the observation stays admissible
    rec = json.loads(next((mixed_world.store / "predictions" / g[3] / "T-90").glob("*.json")).read_text())
    t30 = json.loads(next((mixed_world.store / "predictions" / g[3] / "T-30").glob("*.json")).read_text())
    tip = snaps.parse_time(rec["game"]["scheduled_tipoff_utc"])
    mixed_world.outcome(g[3], tip, {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 9.0, "reb": 3.0, "ast": 2.0}
                                    for p in rec["players"]}, [rec["record_sha256"], t30["record_sha256"]],
                        finalized=tip + timedelta(days=2))
    _, s = run(mixed_world, "status", capsys)
    assert s["integrity"]["subgroup_labels"]["observations_invalid"] == 1
    assert any(a.startswith("subgroup_labels_invalid:1") for a in s["alerts"])


def test_timing_violations_stay_visible_when_excluded_and_load_violations_still_halt(mixed_world, capsys):
    g = [x["game_id"] for x in mixed_world.games]
    code, s = run(mixed_world, "status", capsys)
    # violation at the ACTUAL tip-off: excluded from scoring, still reported (and alerted), no HALT
    assert code == 0 and s["actual_tipoff"]["excluded"] == {"created_after_actual_tipoff": [g[2]]}
    assert s["integrity"]["actual_tipoff_timing_exclusions"] == 1
    assert any(a.startswith("actual_tipoff:created_after_actual_tipoff") for a in s["alerts"])
    # violation at load (created at the scheduled tip-off): HALT, exactly as before
    def late(rec):
        rec["record_created_at_utc"] = rec["game"]["scheduled_tipoff_utc"]
        reseal(rec)
    _replace(mixed_world, g[3], "T-90", late)
    code, s = run(mixed_world, "status", capsys)
    assert code == ps.EXIT_INTEGRITY and s["status"] == "halt"
    assert [t["game_window"] for t in s["records"]["timing_violations"]] == [f"{g[3]}/T-90"]
    code, r = run(mixed_world, "analyze", capsys)
    assert (code, r["status"]) == (ps.EXIT_INTEGRITY, "halt")


def test_analysis_scores_exactly_the_stream_b_population(go_world, tmp_path):
    op = ps.operational(go_world.store, go_world.eligible, FREEZE, go_world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op["_internal"]
    legacy, _ = _legacy_rows(i["records"], i["outcomes"], i["games"], "T-90")
    acc = ps.accuracy_rows(i["observations"]["T-90"]["admissible"], i["records"], i["outcomes"])
    assert acc == legacy
    r = ps.analyze(go_world.store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "a")
    doc = json.loads(Path(r["analysis"]).read_text())
    assert r["verdict"] == "GO" and doc["operational"]["integrity"]["observations_admissible"] == len(legacy)
    assert doc["metrics"]["participation"]["n"] == len(legacy)


# --------------------------------------------------------------------------- dual-stream task 4: paired population


def _pairing(world, window="T-90"):
    op = ps.operational(world.store, world.eligible, FREEZE, world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op["_internal"]
    ob = ps.observations(i["records"], i["outcomes"], i["games"], window)
    return op, ob, ps.pairing_summary(ob["admissible"], window, scope="scored_observations")


def _drop(world, gid, window, mutate):
    """Mutate a record and re-point its outcome at the new seal, so the observation stays admissible."""
    _replace(world, gid, window, mutate)
    shas, tip = [], None
    for w in ("T-90", "T-30"):
        d = world.store / "predictions" / gid / w
        if d.exists():
            rec = json.loads(next(d.glob("*.json")).read_text())
            shas.append(rec["record_sha256"])
            tip = snaps.parse_time(rec["game"]["scheduled_tipoff_utc"])
            players = rec["players"]
    for f in (world.store / "outcomes" / gid).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()
    world.outcome(gid, tip, {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 9.0, "reb": 3.0, "ast": 2.0}
                             for p in players}, shas, finalized=tip + timedelta(days=2))


def test_identical_populations_pair_on_every_endpoint_in_both_windows(tmp_path):
    w = World(tmp_path, days=4, games_per_day=1, players=6, windows=("T-90", "T-30"))
    for window in ("T-90", "T-30"):
        _, ob, pair = _pairing(w, window)
        assert pair["ok"] and pair["failed_endpoints"] == [] and pair["failures_by_reason"] == {}
        assert pair["assessed"] == len(ob["admissible"]) > 0
        for ep in pi.PAIRED_ENDPOINTS:
            e = pair["endpoints"][ep]
            assert e["ok"] and e["paired"] == len(ob["admissible"]) and e["shared_abstention"] == 0


def test_a_missing_8b_endpoint_is_unpaired_and_blocks_go(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def drop_pts(rec):
        for p in rec["players"][:2]:
            p["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES["pts"])
            p["baseline_8b"]["predictions"]["availability_adjusted"].pop(ps.B8_UNCOND["pts"])
            p["paired_eligible"]["pts"] = False            # the record's own flag agrees: not a contradiction
        reseal(rec)
    _drop(w, gid, "T-90", drop_pts)
    _, _, pair = _pairing(w)
    assert not pair["ok"] and pair["failed_endpoints"] == ["pts"]
    assert pair["failures_by_reason"] == {"unpaired_lightgbm_only": 2}
    assert pair["endpoints"]["pts"]["failures"] == {"unpaired_lightgbm_only": 2}
    assert pair["endpoints"]["minutes"]["ok"] and pair["endpoints"]["participation"]["ok"]
    keys = pair["affected_keys"]["pts:unpaired_lightgbm_only"]
    assert len(keys) == 2 and all(k.startswith(f"{gid}/") and k.endswith("/T-90") for k in keys)
    code, s = run(w, "status", capsys)
    assert code == 0 and any(a.startswith("scored_observations:unpaired_lightgbm_only:2") for a in s["alerts"])
    # Stream B's gate fails on its own, so GO is impossible however Stream A scores
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op.pop("_internal")
    m = ps.metrics(ps.accuracy_rows(i["observations"]["T-90"]["admissible"], i["records"], i["outcomes"]))
    d = ps.evaluate(op, m, PROTOCOL)
    assert d["gates"]["paired_populations_identical_stream_b"] is False
    assert d["verdict"] == "NO_GO" and "paired_populations_identical_stream_b" in d["reasons"]


def test_a_contradictory_paired_eligible_flag_is_a_failure(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def lie(rec):
        rec["players"][0]["paired_eligible"]["minutes"] = False      # both values are present: the flag lies
        reseal(rec)
    _drop(w, gid, "T-90", lie)
    _, _, pair = _pairing(w)
    assert pair["failures_by_reason"] == {"contradictory_flag": 1} and pair["failed_endpoints"] == ["minutes"]
    _, s = run(w, "status", capsys)
    assert any(a.startswith("scored_observations:contradictory_flag:1") for a in s["alerts"])
    # a record with no paired_eligible block at all is contradictory on every endpoint, never silently paired
    def strip(rec):
        rec["players"][1].pop("paired_eligible")
        reseal(rec)
    _drop(w, w.games[1]["game_id"], "T-90", strip)
    _, _, pair = _pairing(w)
    assert pair["failures_by_reason"]["contradictory_flag"] == 1 + len(pi.PAIRED_ENDPOINTS)


def test_shared_abstentions_are_not_mismatches(tmp_path):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def both_abstain(rec):
        p = rec["players"][0]
        for st in ("pts", "reb", "ast"):
            p["predictions"]["conditional_on_playing"].pop(pi.LGBM_NAMES[st])
            p["predictions"]["availability_adjusted"].pop(ps.LGBM_UNCOND[st])
            p["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES[st])
            p["baseline_8b"]["predictions"]["availability_adjusted"].pop(ps.B8_UNCOND[st])
            p["paired_eligible"][st] = False
        p["abstention_reasons"] = ["stats_abstained:opponent_history_stale"]
        p["baseline_8b"]["abstention_reasons"] = ["stats_abstained:same_gate_as_lightgbm"]
        reseal(rec)
    _drop(w, gid, "T-90", both_abstain)
    _, ob, pair = _pairing(w)
    assert pair["ok"] and pair["failures_by_reason"] == {}
    for st in ("pts", "reb", "ast"):
        e = pair["endpoints"][st]
        assert e["shared_abstention"] == 1 and e["paired"] == len(ob["admissible"]) - 1 and e["ok"]
    assert pair["endpoints"]["minutes"]["shared_abstention"] == 0
    # the same silence with NO reason on either side is a missing prediction, not a shared abstention
    def silent(rec):
        p = rec["players"][1]
        p["predictions"]["conditional_on_playing"].pop(pi.LGBM_NAMES["ast"])
        p["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES["ast"])
        p["paired_eligible"]["ast"] = False
        reseal(rec)
    _drop(w, w.games[1]["game_id"], "T-90", silent)
    _, _, pair = _pairing(w)
    assert pair["failures_by_reason"] == {"missing_prediction": 1} and pair["failed_endpoints"] == ["ast"]


def test_pending_outcomes_are_counted_separately_and_never_fail_pairing(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    for f in (w.store / "outcomes" / gid).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()
    op, ob, pair = _pairing(w)
    assert pair["ok"] and op["integrity"]["populations"]["outcome_pending"] == 6
    assert pair["assessed"] == len(ob["admissible"]) == 3 * 6
    _, s = run(w, "status", capsys)
    assert not any("unpaired" in a or "contradictory" in a or "missing_prediction" in a for a in s["alerts"])
    assert s["integrity"]["outcome_availability"]["pending"] == [gid]


def test_pairing_never_implies_capture_and_the_ledger_stays_the_denominator(tmp_path, capsys):
    from backend.scripts import research_eligible_games as eg
    from backend.tests.test_eligible_games_ledger import Clock, ev, final
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    shutil.rmtree(w.store / "predictions" / gid)                     # the window was never captured
    ledger = eg.Ledger(tmp_path / "ledger", clock=Clock(w.as_of))
    by_date = defaultdict(list)
    for g in w.games:
        tip = snaps.parse_time(g["scheduled_tipoff_utc"])
        by_date[tip.astimezone(eg.EASTERN).strftime("%Y%m%d")].append(final(ev(g["game_id"], tip)))
    eg.scan(ledger, sorted(by_date), lambda d: {"events": list(by_date[d])})
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA, ledger=tmp_path / "ledger")
    pair = op["integrity"]["paired_population"]
    assert pair["ok"]                                                # what IS there pairs perfectly...
    assert op["eligible_games_source"] == "ledger" and op["eligible_games"] == len(w.games)
    assert op["captured_primary_windows"] == len(w.games) - 1        # ...yet the game is still not captured
    assert op["capture_rate"] == (len(w.games) - 1) / len(w.games) and op["missed_primary_windows"] == [gid]
    assert op["integrity"]["missing_predictions"]["missed_windows"] == 1


def test_record_tampering_still_halts_before_any_pairing_verdict(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    _replace(w, w.games[0]["game_id"], "T-90",
             lambda rec: rec["players"][0]["paired_eligible"].update(minutes=False))   # tampered, not resealed
    code, s = run(w, "status", capsys)
    assert code == ps.EXIT_INTEGRITY and s["status"] == "halt" and s["records"]["hash_mismatches"]
    assert s["records"]["excluded"] == {"record_does_not_verify": 1}
    assert s["integrity"]["paired_population"]["assessed"] == 3 * 6                  # the record never loaded
    code, r = run(w, "analyze", capsys)
    assert (code, r["status"]) == (ps.EXIT_INTEGRITY, "halt")


def test_pairing_diagnostics_add_no_accuracy_metric_and_go_still_passes_both_gates(go_world, capsys, tmp_path):
    code, s = run(go_world, "status", capsys)
    assert code == 0 and s["integrity"]["paired_population"]["ok"]
    text = json.dumps(s).lower()
    for word in ("rmse", "mae", "log_loss", "decile", "coverage", "brier", "auc", "verdict", "probability"):
        assert word not in text, word
    r = ps.analyze(go_world.store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "pair")
    gates = json.loads(Path(r["analysis"]).read_text())["decision"]["gates"]
    assert r["verdict"] == "GO"
    assert gates["paired_populations_identical"] and gates["paired_populations_identical_stream_b"]


# ------------------------------------------------------------------- dual-stream task 4B: pairing before outcomes


def _no_outcomes(world):
    """Every game still in progress: the records are sealed, no outcome exists yet."""
    for d in (world.store / "outcomes").glob("*"):
        for f in d.glob("*.json"):
            os.chmod(f, 0o644); f.unlink()
    return world


def _pre(world, window="T-90"):
    op = ps.operational(world.store, world.eligible, FREEZE, world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op["_internal"]
    items = ps.prediction_pairing(i["records"], i["games"], window)
    return op, items, ps.pairing_summary(items, window, scope="prediction_records")


def test_predictions_pair_before_their_games_finish(tmp_path, capsys):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6, windows=("T-90", "T-30")))
    op, items, pair = _pre(w)
    assert len(items) == 4 * 6 and pair["ok"] and pair["scope"] == "prediction_records"
    for it in items:
        assert tuple(it) == ps.PAIRING_ITEM_FIELDS and it["record_sha256"]
    for ep in pi.PAIRED_ENDPOINTS:
        assert pair["endpoints"][ep] == {"assessed": 24, "paired": 24, "shared_abstention": 0,
                                         "failures": {}, "ok": True}
    # nothing is scored and nothing is captured-by-pairing: the populations stay apart
    pops = op["integrity"]["populations"]
    assert pops == {"prediction_records_available": 24, "observations_admissible": 0,
                    "outcome_pending": 24, "excluded_or_invalid": 0}
    assert op["scored_primary_rows"] == 0 and op["integrity"]["paired_population_scored"]["assessed"] == 0
    assert op["captured_primary_windows"] == 4 and op["eligible_games"] == 4
    code, s = run(w, "status", capsys)
    assert code == 0 and s["status"] == "ok" and s["integrity"]["paired_population"]["ok"]


def test_an_unpaired_prediction_is_caught_while_its_outcome_is_still_pending(tmp_path, capsys):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    gid = w.games[0]["game_id"]
    def drop_reb(rec):
        p = rec["players"][0]
        p["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES["reb"])
        p["paired_eligible"]["reb"] = False
        reseal(rec)
    _replace(w, gid, "T-90", drop_reb)
    op, _, pair = _pre(w)
    assert not pair["ok"] and pair["failed_endpoints"] == ["reb"]
    assert pair["failures_by_reason"] == {"unpaired_lightgbm_only": 1}
    assert pair["affected_keys"]["reb:unpaired_lightgbm_only"] == [f"{gid}/{gid}000/T-90"]
    # it is a pre-outcome finding: no outcome, no scored row, no HALT, and the scored gate is unaffected
    assert op["integrity"]["populations"]["observations_admissible"] == 0
    assert op["integrity"]["paired_population_scored"]["ok"]
    code, s = run(w, "status", capsys)
    assert code == 0 and s["status"] == "ok"
    assert any(a.startswith("prediction_records:unpaired_lightgbm_only:1") for a in s["alerts"])
    assert not any(a.startswith("scored_observations:") for a in s["alerts"])


def test_shared_abstentions_and_abstained_players_pair_cleanly_before_outcomes(tmp_path):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    gid = w.games[0]["game_id"]
    def abstain(rec):
        whole = rec["players"][0]                       # a player both pipelines declined entirely
        whole.update(status="abstained", abstention_reasons=["own_team_history_stale"],
                     predictions={}, paired_eligible={k: False for k in pi.PAIRED_ENDPOINTS})
        whole["baseline_8b"] = {"status": "abstained", "abstention_reasons": ["own_team_history_stale"],
                                "predictions": {}}
        part = rec["players"][1]                        # and one declined on the stats gate only
        for st in ("pts", "reb", "ast"):
            part["predictions"]["conditional_on_playing"].pop(pi.LGBM_NAMES[st])
            part["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES[st])
            part["paired_eligible"][st] = False
        part["abstention_reasons"] = ["stats_abstained:opponent_history_stale"]
        part["baseline_8b"]["abstention_reasons"] = ["stats_abstained:same_gate_as_lightgbm"]
        reseal(rec)
    _replace(w, gid, "T-90", abstain)
    op, items, pair = _pre(w)
    assert pair["ok"] and pair["failures_by_reason"] == {}
    assert pair["endpoints"]["participation"]["shared_abstention"] == 1          # the wholly abstained player
    assert pair["endpoints"]["minutes"]["shared_abstention"] == 1
    assert pair["endpoints"]["pts"]["shared_abstention"] == 2                    # plus the stats-gate one
    assert {it["player_status"] for it in items} == {"predicted", "abstained"}
    # the abstained player is still never a scoring candidate
    assert len(items) == 24 and op["integrity"]["populations"]["prediction_records_available"] == 24


def test_a_contradictory_flag_is_caught_before_any_outcome_exists(tmp_path, capsys):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    def lie(rec):
        rec["players"][0]["paired_eligible"]["ast"] = False       # the value is there: the flag lies
        reseal(rec)
    _replace(w, w.games[0]["game_id"], "T-90", lie)
    _, _, pair = _pre(w)
    assert pair["failures_by_reason"] == {"contradictory_flag": 1} and pair["failed_endpoints"] == ["ast"]
    _, s = run(w, "status", capsys)
    assert any(a.startswith("prediction_records:contradictory_flag:1") for a in s["alerts"])


def test_a_missing_record_is_not_a_pairing_failure_unlike_a_missing_endpoint(tmp_path):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    shutil.rmtree(w.store / "predictions" / w.games[0]["game_id"])
    op, items, pair = _pre(w)
    assert pair["ok"] and len(items) == 3 * 6                     # absent records cannot be paired at all
    assert op["integrity"]["populations"]["prediction_records_available"] == 18
    assert op["captured_primary_windows"] == 3 and op["missed_primary_windows"] == [w.games[0]["game_id"]]
    assert op["integrity"]["missing_predictions"]["missed_windows"] == 1
    # a missing endpoint inside a record that IS there is a failure
    def drop(rec):
        rec["players"][0]["predictions"]["conditional_on_playing"].pop(pi.LGBM_NAMES["minutes"])
        rec["players"][0]["paired_eligible"]["minutes"] = False
        reseal(rec)
    _replace(w, w.games[1]["game_id"], "T-90", drop)
    _, _, pair = _pre(w)
    assert pair["failures_by_reason"] == {"unpaired_step8b_only": 1}


def test_each_window_is_paired_independently_before_outcomes(tmp_path):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6, windows=("T-90", "T-30")))
    def drop_t30(rec):
        rec["players"][0]["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES["pts"])
        rec["players"][0]["paired_eligible"]["pts"] = False
        reseal(rec)
    _replace(w, w.games[0]["game_id"], "T-30", drop_t30)
    _, items90, p90 = _pre(w, "T-90")
    _, items30, p30 = _pre(w, "T-30")
    assert len(items90) == len(items30) == 24
    assert {it["window"] for it in items90} == {"T-90"} and {it["window"] for it in items30} == {"T-30"}
    assert p90["ok"] and p90["window"] == "T-90"
    assert not p30["ok"] and p30["window"] == "T-30" and p30["failed_endpoints"] == ["pts"]


def test_collecting_the_outcome_does_not_change_the_earlier_pairing_verdict(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def drop_ast(rec):
        rec["players"][0]["baseline_8b"]["predictions"]["conditional_on_playing"].pop(pi.BASELINE_NAMES["ast"])
        rec["players"][0]["paired_eligible"]["ast"] = False
        reseal(rec)
    _drop(w, gid, "T-90", drop_ast)                 # record mutated, outcome re-pointed at the new seal
    saved = next(iter((w.store / "outcomes" / gid).glob("*.json"))).read_text()
    _no_outcomes(w)
    _, items_before, before = _pre(w)
    assert before["failures_by_reason"] == {"unpaired_lightgbm_only": 1}
    write(w.store / "outcomes" / gid / "back.json", json.loads(saved))         # the game finishes
    op, items_after, after = _pre(w)
    assert {k: v for k, v in after.items() if k != "window"} == {k: v for k, v in before.items() if k != "window"}
    assert [(i["game_id"], i["athlete_id"], i["pairing"]) for i in items_after] == \
           [(i["game_id"], i["athlete_id"], i["pairing"]) for i in items_before]
    # now that an outcome exists the same failure also reaches the scored population and its gate
    assert op["integrity"]["populations"]["observations_admissible"] == 6
    assert not op["integrity"]["paired_population_scored"]["ok"]
    _, s = run(w, "status", capsys)
    assert any(a.startswith("prediction_records:unpaired_lightgbm_only:1") for a in s["alerts"])
    assert any(a.startswith("scored_observations:unpaired_lightgbm_only:1") for a in s["alerts"])


def test_a_pending_outcome_pairing_failure_is_never_a_no_go_gate(go_world, tmp_path, capsys):
    """A record whose game has no outcome is not in the scored population, so it never fails the gate.

    Task 4C adds the other half: an UNRESOLVED defect still caps the verdict at INCONCLUSIVE.
    """
    op = ps.operational(go_world.store, go_world.eligible, FREEZE, go_world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op.pop("_internal")
    m = ps.metrics(ps.accuracy_rows(i["observations"]["T-90"]["admissible"], i["records"], i["outcomes"]))
    # an unpaired, outcome-less record injected into the record population only
    broken = {**op["integrity"], "paired_population": {**op["integrity"]["paired_population"],
                                                       "ok": False, "failed_endpoints": ["ast"],
                                                       "failures_by_reason": {"unpaired_lightgbm_only": 1}}}
    d = ps.evaluate({**op, "integrity": broken}, m, PROTOCOL)
    assert d["verdict"] == "GO" and d["gates"]["paired_populations_identical_stream_b"] is True
    # the same failure inside the SCORED population does gate it
    d2 = ps.evaluate({**op, "integrity": {**op["integrity"],
                                          "paired_population_scored": {**op["integrity"]["paired_population_scored"],
                                                                       "ok": False}}}, m, PROTOCOL)
    assert d2["verdict"] == "NO_GO" and "paired_populations_identical_stream_b" in d2["reasons"]


def test_pre_outcome_status_reports_no_accuracy_metric(tmp_path, capsys):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    code, s = run(w, "status", capsys)
    assert code == 0 and s["integrity"]["populations"]["outcome_pending"] == 24
    text = json.dumps(s).lower()
    for word in ("rmse", "mae", "log_loss", "decile", "coverage", "brier", "auc", "verdict", "probability", "accuracy"):
        assert word not in text, word


# ------------------------------------------------------------------- task 4C: closed categories, unconditional, disposition


def _ok_completeness():
    return {"required": list(PROTOCOL["subgroups"]["groups"]), "evaluated": [], "missing": [],
            "diagnostic_only": [], "why_missing": {}}


def test_a_label_outside_its_closed_category_is_invalid_evidence(tmp_path):
    w = World(tmp_path, days=3, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def bad(rec):
        rec["players"][0]["subgroup_labels"]["labels"]["dnp_l10"] = "lots"       # not a defined level
        rec["players"][1]["subgroup_labels"]["labels"]["back_to_back"] = ""      # malformed
        rec["players"][2]["subgroup_labels"]["labels"]["low_minutes_l10"] = None
        reseal(rec)
    _drop(w, gid, "T-90", bad)
    op, ob, _ = _pairing(w)
    p0, p1, p2 = [o for o in ob["admissible"] if o["game_id"] == gid][:3]
    assert p0["subgroup_labels"]["status"] == "invalid" and p0["subgroup_labels"]["invalid"] == ["dnp_l10"]
    assert p1["subgroup_labels"]["status"] == "missing"          # "" never counts as a level
    assert p2["subgroup_labels"]["status"] == "missing"
    # the reader used for scoring reports it as invalid, never as a level of its own
    rec = json.loads(next((w.store / "predictions" / gid / "T-90").glob("*.json")).read_text())
    assert ps.scoring_label(rec["players"][0], "dnp_l10") == ps.INVALID_LABEL
    assert ps.label_of(rec["players"][0], "dnp_l10") == "lots"
    assert ps.scoring_label(rec["players"][0], "back_to_back") in ("back_to_back", "rested", ps.INDETERMINATE)


def test_an_invalid_label_cannot_count_as_an_evaluated_subgroup(tmp_path, capsys):
    w = World(tmp_path, days=45, games_per_day=2, players=45, seed=4242)
    gid = w.games[0]["game_id"]
    def bad(rec):
        rec["players"][0]["subgroup_labels"]["labels"]["dnp_l10"] = "lots"
        reseal(rec)
    _drop(w, gid, "T-90", bad)
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op.pop("_internal")
    m = ps.metrics(ps.accuracy_rows(i["observations"]["T-90"]["admissible"], i["records"], i["outcomes"]))
    assert m["subgroups"]["rows_with_invalid_label"]["dnp_l10"] == 1
    assert "dnp_l10" not in m["subgroups"]["evaluated"] or m["subgroups"]["evaluated"]["dnp_l10"] == []
    why = m["subgroups"]["not_evaluated_because"]["dnp_l10"]
    assert why and all("outside its category" in x for x in why)
    d = ps.evaluate(op, m, PROTOCOL)
    assert d["protocol_decide_verdict"] == "GO" and d["verdict"] == "INCONCLUSIVE"
    assert "subgroup 'DNP in last 10 (0, 1-3, 4+)' not evaluated" in d["reasons"]
    # the other three subgroups are unaffected, and unmapped ESPN statuses stay tracked on their own
    assert d["subgroup_completeness"]["missing"] == ["DNP in last 10 (0, 1-3, 4+)"]
    assert m["subgroups"]["unmapped_injury_levels"] == []
    _, s = run(w, "status", capsys)
    assert any(a.startswith("subgroup_labels_outside_closed_category") for a in s["alerts"])


def test_unmapped_injury_statuses_stay_separate_from_label_validity(tmp_path):
    w = World(tmp_path, days=3, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def suspend(rec):
        rec["players"][0]["source_status"]["espn_injury_status"] = "Suspension"
        reseal(rec)
    _drop(w, gid, "T-90", suspend)
    op, ob, _ = _pairing(w)
    o = next(o for o in ob["admissible"] if o["game_id"] == gid)
    assert o["injury"] == "unmapped:Suspension" and o["subgroup_labels"]["status"] == "present"
    i = op["_internal"]
    m = ps.metrics(ps.accuracy_rows(ob["admissible"], i["records"], i["outcomes"]))
    assert m["subgroups"]["unmapped_injury_levels"] == ["unmapped:Suspension"]
    assert all(v == 0 for v in m["subgroups"]["rows_with_invalid_label"].values())


def test_a_one_sided_unconditional_output_is_a_pairing_failure(tmp_path, capsys):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    gid = w.games[0]["game_id"]
    def drop_uncond(rec):
        # the conditional pair is intact and paired_eligible is right: only the SCORED value is missing
        rec["players"][0]["baseline_8b"]["predictions"]["availability_adjusted"].pop(ps.B8_UNCOND["pts"])
        rec["players"][1]["predictions"]["availability_adjusted"].pop(ps.LGBM_UNCOND["reb"])
        rec["players"][2]["predictions"]["availability_adjusted"].pop(ps.LGBM_UNCOND["ast"])
        rec["players"][2]["baseline_8b"]["predictions"]["availability_adjusted"].pop(ps.B8_UNCOND["ast"])
        reseal(rec)
    _replace(w, gid, "T-90", drop_uncond)
    _, items, pair = _pre(w)
    states = {i["athlete_id"]: i["pairing"] for i in items}
    assert states[f"{gid}000"]["pts"] == "unpaired_unconditional_lightgbm_only"
    assert states[f"{gid}001"]["reb"] == "unpaired_unconditional_step8b_only"
    assert states[f"{gid}002"]["ast"] == "missing_unconditional"
    assert states[f"{gid}000"]["minutes"] == "paired" and states[f"{gid}000"]["participation"] == "paired"
    assert pair["failures_by_reason"] == {"missing_unconditional": 1, "unpaired_unconditional_lightgbm_only": 1,
                                          "unpaired_unconditional_step8b_only": 1}
    assert pair["failed_endpoints"] == ["ast", "pts", "reb"]
    _, s = run(w, "status", capsys)
    assert any(a.startswith("prediction_records:missing_unconditional:1") for a in s["alerts"])
    text = json.dumps(s).lower()
    for word in ("rmse", "mae", "log_loss", "decile", "brier", "auc", "verdict"):
        assert word not in text, word


def test_an_unconditional_pair_is_not_owed_when_participation_is_a_shared_abstention(tmp_path):
    w = _no_outcomes(World(tmp_path, days=4, games_per_day=1, players=6))
    gid = w.games[0]["game_id"]
    def no_participation(rec):
        p = rec["players"][0]
        for side, key in ((p["predictions"], ps.LGBM_UNCOND), (p["baseline_8b"]["predictions"], ps.B8_UNCOND)):
            side.pop("participation_probability")
            side.pop("availability_adjusted")               # inference writes none without participation
        p["abstention_reasons"] = ["participation_ineligible:no_earlier_listing"]
        p["baseline_8b"]["abstention_reasons"] = ["participation_ineligible:no_earlier_listing"]
        p["paired_eligible"]["participation"] = False
        reseal(rec)
    _replace(w, gid, "T-90", no_participation)
    _, items, pair = _pre(w)
    st = next(i["pairing"] for i in items if i["athlete_id"] == f"{gid}000")
    assert st["participation"] == "shared_abstention"
    assert all(st[ep] == "paired" for ep in ("minutes", "pts", "reb", "ast"))    # nothing was owed
    assert pair["ok"] and pair["failures_by_reason"] == {}


def test_record_scope_failures_are_dispositioned_and_never_vanish(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    g = [x["game_id"] for x in w.games]
    def defect(rec):
        rec["players"][0]["paired_eligible"]["ast"] = False      # contradictory: the value is present
        reseal(rec)
    # game 0: defect + outcome present       -> in the scored population (the gate sees it)
    _drop(w, g[0], "T-90", defect)
    # game 1: defect + outcome pending       -> unresolved
    _replace(w, g[1], "T-90", defect)
    for f in (w.store / "outcomes" / g[1]).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()
    # game 2: defect + the player is out of scoring for good (unknown outcome label) -> legitimate
    _replace(w, g[2], "T-90", defect)
    rec2 = json.loads(next((w.store / "predictions" / g[2] / "T-90").glob("*.json")).read_text())
    tip2 = snaps.parse_time(rec2["game"]["scheduled_tipoff_utc"])
    labels2 = {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 9.0, "reb": 3.0, "ast": 2.0}
               for p in rec2["players"]}
    labels2[rec2["players"][0]["athlete_id"]] = {"label": "unknown", "minutes": None, "pts": None,
                                                 "reb": None, "ast": None}
    for f in (w.store / "outcomes" / g[2]).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()
    w.outcome(g[2], tip2, labels2, [rec2["record_sha256"]], finalized=tip2 + timedelta(days=2))
    op = ps.operational(w.store, w.eligible, FREEZE, w.as_of, PROTOCOL, PROTOCOL_SHA)
    disp = op["integrity"]["paired_population_disposition"]
    assert disp["counts"] == {"in_scored_population": 1, "legitimately_excluded": 1, "unresolved": 1}
    assert disp["keys"]["in_scored_population"] == [f"{g[0]}/{g[0]}000/T-90"]
    assert disp["keys"]["unresolved"] == [f"{g[1]}/{g[1]}000/T-90"]
    assert disp["keys"]["legitimately_excluded"] == [f"{g[2]}/{g[2]}000/T-90"]
    assert disp["by_exclusion_reason"] == {"outcome_pending": 1, "outcome_unknown": 1}
    assert not disp["ok"] and disp["unresolved"] == 1
    assert op["integrity"]["paired_population"]["failures_by_reason"] == {"contradictory_flag": 3}
    assert op["integrity"]["paired_population_scored"]["failures_by_reason"] == {"contradictory_flag": 1}
    _, s = run(w, "status", capsys)
    assert any(a.startswith("pairing_defect_unresolved:1") for a in s["alerts"])


def test_an_unresolved_defect_cannot_reach_go_and_a_legitimate_one_does_not_cap(go_world, tmp_path):
    base = {"verdict": "GO", "reasons": []}
    none = {"window": "T-90", "counts": {}, "keys": {}, "keys_truncated": [], "by_exclusion_reason": {},
            "unresolved": 0, "ok": True}
    assert ps.guarded_decision(base, _ok_completeness(), none)["verdict"] == "GO"
    legit = {**none, "counts": {"legitimately_excluded": 3, "in_scored_population": 0, "unresolved": 0}}
    assert ps.guarded_decision(base, _ok_completeness(), legit)["verdict"] == "GO"
    unresolved = {**none, "unresolved": 2, "ok": False}
    d = ps.guarded_decision(base, _ok_completeness(), unresolved)
    assert d["verdict"] == "INCONCLUSIVE" and d["protocol_decide_verdict"] == "GO"
    assert any("unresolved pairing defect" in r for r in d["reasons"])
    assert ps.guarded_decision({"verdict": "NO_GO", "reasons": ["x"]}, _ok_completeness(), unresolved)["verdict"] == "NO_GO"
    # the real GO analysis is unaffected: no record-scope defect exists there
    r = ps.analyze(go_world.store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "c")
    doc = json.loads(Path(r["analysis"]).read_text())
    assert r["verdict"] == "GO" and doc["decision"]["pairing_disposition"]["unresolved"] == 0
    assert doc["decision"]["subgroup_completeness"]["diagnostic_only"] == ["window (T-90, T-30)"]
    assert doc["secondary_window"]["note"].startswith("reported only")


# ------------------------------------------------- task 4D: invalid label metadata must not become a statistic


@pytest.fixture(scope="module")
def spoiled_world(tmp_path_factory):
    """GO-shaped, but every 5th player's `back_to_back` label is out of category AND its LightGBM error
    is 2.5 sigma, worse than 8B's 1.5 sigma in those rows only. The invalid rows are therefore a pure,
    strongly degraded bucket: exactly the artifact a naive bucketing of malformed metadata would report."""
    return World(tmp_path_factory.mktemp("spoiled"), invalid_label="back_to_back", invalid_every=5,
                 invalid_noise=2.5, seed=5151)


@pytest.fixture(scope="module")
def mislabelled_world(tmp_path_factory):
    """The same invalid labels, but the predictions are untouched: the labels are the ONLY defect."""
    return World(tmp_path_factory.mktemp("mislabelled"), invalid_label="back_to_back", invalid_every=5,
                 seed=5151)


def _metrics_of(world):
    op = ps.operational(world.store, world.eligible, FREEZE, world.as_of, PROTOCOL, PROTOCOL_SHA)
    i = op.pop("_internal")
    rows_ = ps.accuracy_rows(i["observations"]["T-90"]["admissible"], i["records"], i["outcomes"])
    return op, rows_, ps.metrics(rows_)


def _bucket_rmse_ratio(rows_, st, key, level):
    """The degradation ratio the invalid bucket WOULD have produced (LightGBM RMSE / 8B RMSE - 1)."""
    import numpy as np_
    a, b = [], []
    for r in rows_:
        if ps.label_of(r["player"], key) != level:
            continue
        y = 0.0 if r["outcome"]["label"] == "dnp" else r["outcome"].get(st)
        if y is None:
            continue
        pa = ((r["player"]["predictions"].get("availability_adjusted") or {}).get(ps.LGBM_UNCOND[st]))
        pb = ((r["player"]["baseline_8b"]["predictions"].get("availability_adjusted") or {}).get(ps.B8_UNCOND[st]))
        a.append((pa - y) ** 2); b.append((pb - y) ** 2)
    ra, rb = np_.sqrt(np_.mean(a)), np_.sqrt(np_.mean(b))
    return len(a), float(ra / rb - 1)


def test_invalid_label_rows_are_counted_and_never_become_a_statistical_level(spoiled_world):
    op, rows_, m = _metrics_of(spoiled_world)
    sg = m["subgroups"]
    n_invalid = sg["rows_with_invalid_label"]["back_to_back"]
    assert n_invalid >= 200, n_invalid          # the reproduction needs a reliability-floor-sized bucket
    # the artifact really was available: bucketed on the raw label, these rows degrade well past the limit
    n, ratio = _bucket_rmse_ratio(rows_, "pts", "back_to_back", "lots")
    assert n >= pp.RELIABLE_N and ratio > pp.SUBGROUP_DEGRADATION_MAX, (n, ratio)
    # the count and its size are preserved as evidence...
    assert sg["sizes"][f"pts|back_to_back={ps.INVALID_LABEL}"] == n_invalid
    assert sg["non_evidence_levels"][f"pts|back_to_back={ps.INVALID_LABEL}"] == n_invalid
    # ...but no degradation statistic is ever computed from it, for any endpoint
    assert not [k for k in sg["reliable_degradation"] if ps.INVALID_LABEL in k]
    assert not [k for k in sg["reliable_degradation"] if ps.MISSING_LABEL in k]
    assert sg["excluded_from_degradation"] == [ps.INVALID_LABEL, ps.MISSING_LABEL]
    # the subgroup is still not evaluated, and says why
    assert sg["evaluated"]["back_to_back"] == []
    assert all("outside its category" in x for x in sg["not_evaluated_because"]["back_to_back"])
    # the valid subgroups are untouched and still evaluated on every endpoint
    for g in ("home", "season_type", "espn_injury_status", "low_minutes_l10", "dnp_l10", "team_changed_l10"):
        assert sorted(sg["evaluated"][g]) == sorted(pp.STATS), g
    # requirement 5: the spoiled observations still count in the primary endpoints
    for st in pp.STATS:
        assert m["unconditional"][st]["n"] == len(rows_)
    assert m["participation"]["n"] == len(rows_)
    # and no artificial degradation reason reaches the decision
    d = ps.evaluate(op, m, PROTOCOL)
    assert not [r for r in d["reasons"] if "degraded" in r and "back_to_back" in r]


def test_invalid_labels_alone_give_inconclusive_not_no_go(mislabelled_world):
    op, rows_, m = _metrics_of(mislabelled_world)
    assert m["subgroups"]["rows_with_invalid_label"]["back_to_back"] >= 200
    d = ps.evaluate(op, m, PROTOCOL)
    assert d["gates"] == {k: True for k in d["gates"]}                      # no gate fails: not a NO_GO
    # the protocol's own decision is GO -- nothing is statistically wrong -- and the guard caps it
    assert d["protocol_decide_verdict"] == "GO" and d["verdict"] == "INCONCLUSIVE"
    assert d["reasons"] == ["subgroup 'back-to-back' not evaluated"]      # the labels are the only defect
    assert d["subgroup_completeness"]["missing"] == ["back-to-back"]
    assert not [r for r in d["reasons"] if "degraded" in r]


def test_genuine_degradation_in_a_valid_subgroup_is_still_reported(tmp_path):
    """The same badly predicted players, but carrying a VALID label: the degradation must still bite."""
    w = World(tmp_path, invalid_label="back_to_back", invalid_every=5, invalid_noise=2.5,
              bad_level="back_to_back", seed=5151)                # inside the closed category
    op, rows_, m = _metrics_of(w)
    sg = m["subgroups"]
    assert sg["rows_with_invalid_label"]["back_to_back"] == 0 and sg["non_evidence_levels"] == {}
    assert sorted(sg["evaluated"]["back_to_back"]) == sorted(pp.STATS)
    degraded = [k for k, v in sg["reliable_degradation"].items()
                if "back_to_back=back_to_back" in k and v > pp.SUBGROUP_DEGRADATION_MAX]
    assert len(degraded) == len(pp.STATS), sg["reliable_degradation"]
    d = ps.evaluate(op, m, PROTOCOL)
    assert d["verdict"] == "INCONCLUSIVE" and any("degraded" in r for r in d["reasons"])
    assert d["subgroup_completeness"]["missing"] == []             # the evidence was valid; the group degraded


def test_an_independent_no_go_stays_no_go_with_invalid_labels(tmp_path):
    w = World(tmp_path, days=45, games_per_day=2, players=45, lgbm_noise=8.0, b8_noise=0.05,
              p_noise=0.2, b8_p_noise=0.01, invalid_label="dnp_l10", invalid_every=5, seed=777)
    op, rows_, m = _metrics_of(w)
    assert m["subgroups"]["rows_with_invalid_label"]["dnp_l10"] >= 200
    d = ps.evaluate(op, m, PROTOCOL)
    assert d["verdict"] == "NO_GO" and any("worse" in r for r in d["reasons"])


def test_indeterminate_and_unmapped_levels_survive_the_fix(tmp_path):
    w = World(tmp_path, days=6, games_per_day=1, players=10, seed=99)
    gid = w.games[0]["game_id"]
    def mark(rec):
        rec["players"][0]["subgroup_labels"]["labels"]["back_to_back"] = ps.INDETERMINATE
        rec["players"][1]["source_status"]["espn_injury_status"] = "Suspension"
        reseal(rec)
    _drop(w, gid, "T-90", mark)
    op, ob, _ = _pairing(w)
    i = op["_internal"]
    m = ps.metrics(ps.accuracy_rows(ob["admissible"], i["records"], i["outcomes"]))
    sg = m["subgroups"]
    assert sg["sizes"][f"pts|back_to_back={ps.INDETERMINATE}"] == 1       # a real, defined level
    assert f"pts|back_to_back={ps.INDETERMINATE}" not in sg["non_evidence_levels"]
    assert ps.INDETERMINATE not in ps.NON_EVIDENCE_LEVELS
    assert sg["unmapped_injury_levels"] == ["unmapped:Suspension"]
    assert sg["sizes"]["pts|espn_injury_status=unmapped:Suspension"] == 1
    assert all(v == 0 for v in sg["rows_with_invalid_label"].values())


def test_invalid_label_keys_and_alerts_are_reported_by_status(tmp_path, capsys):
    w = World(tmp_path, days=4, games_per_day=1, players=6)
    gid = w.games[0]["game_id"]
    def bad(rec):
        rec["players"][0]["subgroup_labels"]["labels"]["team_changed_l10"] = "maybe"
        reseal(rec)
    _drop(w, gid, "T-90", bad)
    code, s = run(w, "status", capsys)
    sl = s["integrity"]["subgroup_labels"]
    assert code == 0 and sl["observations_invalid"] == 1
    assert sl["invalid_by_label"] == {"team_changed_l10": 1}
    assert sl["invalid_keys"] == [f"{gid}/{gid}000/T-90"]
    assert any(a.startswith("subgroup_labels_invalid:1") for a in s["alerts"])
    assert any(a.startswith("subgroup_labels_outside_closed_category") for a in s["alerts"])
    text = json.dumps(s).lower()
    for word in ("rmse", "mae", "log_loss", "decile", "brier", "auc", "verdict", "degrad"):
        assert word not in text, word


# ------------------------------------------------------------------- task 5: sealed integrity evidence manifest


def _manifest(world, as_of=None, ledger=None):
    op = ps.operational(world.store, world.eligible, FREEZE, as_of or world.as_of, PROTOCOL, PROTOCOL_SHA,
                        ledger=ledger)
    return op, ps.build_manifest(op, PROTOCOL, PROTOCOL_SHA)


def _mw(tmp_path, **kw):
    return World(tmp_path, days=4, games_per_day=1, players=6, windows=("T-90", "T-30"), **kw)


def test_the_manifest_is_deterministic_and_sealed_over_everything_but_its_hash(tmp_path):
    w = _mw(tmp_path)
    _, m1 = _manifest(w)
    _, m2 = _manifest(w)
    assert ps.verify_manifest(m1) and m1["manifest_sha256"] == m2["manifest_sha256"]
    assert pp.canonical(m1) == pp.canonical(m2)                      # byte-identical, not merely equal
    assert m1["schema_version"] == "integrity-manifest-1" and m1["label"] == "RESEARCH_ONLY"
    assert not [k for k in m1 if "as_of" in k or "days" in k]       # no clock-derived value in the body
    # the seal covers the body only, and detects any change to it
    body = {k: v for k, v in m1.items() if k != "manifest_sha256"}
    assert ps.manifest_sha256(m1) == pp.hashlib.sha256(pp.canonical(body).encode()).hexdigest()
    assert not ps.verify_manifest({**m1, "freeze_utc": "2020-01-01T00:00:00Z"})
    assert not ps.verify_manifest({**m1, "manifest_sha256": "0" * 64})


def test_the_manifest_covers_both_windows_independently(tmp_path):
    w = _mw(tmp_path)
    _, m = _manifest(w)
    assert sorted(m["windows"]) == ["T-30", "T-90"]
    p, d = m["windows"]["T-90"], m["windows"]["T-30"]
    for ev, win in ((p, "T-90"), (d, "T-30")):
        assert ev["window"] == win and len(ev["admissible_keys"]) == 4 * 6
        assert all(k.endswith(f"/{win}") for k in ev["admissible_keys"])
        assert all(k.endswith(f"/{win}") for k in ev["endpoint_pairing"])
        assert set(ev["prediction_records"]) == {g["game_id"] for g in w.games}
        assert ev["capture"]["capture_rate"] == 1.0
    # the two windows carry different record hashes and are never merged
    assert {r["record_sha256"] for r in p["prediction_records"].values()} != \
           {r["record_sha256"] for r in d["prediction_records"].values()}
    assert m["vocabulary"]["windows"] == {"primary": "T-90", "diagnostic": "T-30"}
    # provenance identity
    assert m["protocol"]["sha256"] == PROTOCOL_SHA
    assert m["protocol"]["frozen_inputs"]["model_files_sha256"] == dict(sorted(FI["model_files_sha256"].items()))
    assert m["protocol"]["frozen_inputs"]["interval_source_sha256"] == FI["interval_source_sha256"]
    assert m["protocol"]["record_schema_endpoint" if False else "record_schema_accepted"] == pi.RECORD_SCHEMA


def test_the_vocabulary_is_taken_from_the_live_definitions(tmp_path):
    _, m = _manifest(_mw(tmp_path))
    v = m["vocabulary"]
    assert v["non_evidence_levels"] == list(ps.NON_EVIDENCE_LEVELS)
    assert v["terminal_exclusions"] == sorted(ps.TERMINAL_EXCLUSIONS)
    assert v["pairing_states_ok"] == list(ps.PAIRING_OK) and v["pairing_states_failed"] == list(ps.PAIRING_FAIL)
    assert v["label_levels"] == {k: list(x) for k, x in ps.LABEL_LEVELS.items()}
    assert v["paired_endpoints"] == list(pi.PAIRED_ENDPOINTS)
    assert v["exclusion_reasons"] == sorted(ps.EXCLUSION_REASONS)


def test_changing_a_record_or_an_outcome_changes_the_manifest(tmp_path):
    w = _mw(tmp_path)
    _, before = _manifest(w)
    _drop(w, w.games[0]["game_id"], "T-90", lambda rec: rec["players"][0].update(flags=["touched"]) or reseal(rec))
    _, after = _manifest(w)
    assert after["manifest_sha256"] != before["manifest_sha256"]
    assert after["windows"]["T-90"]["prediction_records"][w.games[0]["game_id"]]["record_sha256"] != \
           before["windows"]["T-90"]["prediction_records"][w.games[0]["game_id"]]["record_sha256"]
    assert after["input_inventory"]["entries_sha256"] != before["input_inventory"]["entries_sha256"]


def test_a_tampered_record_or_outcome_never_reaches_the_manifest(tmp_path, capsys):
    w = _mw(tmp_path)
    gid = w.games[0]["game_id"]
    _replace(w, gid, "T-90", lambda rec: rec["players"][0]["predictions"].update(participation_probability=0.5))
    op, m = _manifest(w)
    assert gid not in m["windows"]["T-90"]["prediction_records"]          # excluded by the seal check
    assert m["input_inventory"]["ok"] is False
    assert any("record_hash_mismatch" in d for d in m["input_inventory"]["defects"])
    assert any("record_hash_mismatch" in d or "inventory:" in d for d in m["unresolved_integrity_defects"])
    code, s = run(w, "status", capsys)
    assert code == ps.EXIT_INTEGRITY and s["status"] == "halt"
    code, r = run(w, "analyze", capsys)
    assert (code, r["status"]) == (ps.EXIT_INTEGRITY, "halt")
    # a tampered outcome file is unverifiable and is reported as an inventory defect
    w2 = _mw(tmp_path / "b")
    g2 = w2.games[0]["game_id"]
    f = next((w2.store / "outcomes" / g2).glob("*.json"))
    o = json.loads(f.read_text()); o["players"][next(iter(o["players"]))]["pts"] = 99.0
    os.chmod(f, 0o644); f.write_text(json.dumps(o))
    _, m2 = _manifest(w2)
    assert m2["input_inventory"]["ok"] is False
    assert any("unverifiable_outcome_file" in d for d in m2["input_inventory"]["defects"])
    assert g2 not in m2["outcomes"]


def test_ledger_corruption_is_detected_before_any_manifest_exists(tmp_path):
    from backend.scripts import research_eligible_games as eg
    from backend.tests.test_eligible_games_ledger import Clock, ev, final
    w = _mw(tmp_path)
    ledger = eg.Ledger(tmp_path / "ledger", clock=Clock(w.as_of))
    by_date = defaultdict(list)
    for g in w.games:
        tip = snaps.parse_time(g["scheduled_tipoff_utc"])
        by_date[tip.astimezone(eg.EASTERN).strftime("%Y%m%d")].append(final(ev(g["game_id"], tip)))
    eg.scan(ledger, sorted(by_date), lambda d: {"events": list(by_date[d])})
    _, good = _manifest(w, ledger=tmp_path / "ledger")
    assert good["input_inventory"]["ledger_head_sha256"] and good["ledger"]["ledger_lines"]
    assert good["input_inventory"]["ledger_head_sha256"] == good["ledger"]["ledger_head_sha256"]
    lines = (tmp_path / "ledger" / "ledger.jsonl").read_text().splitlines()
    doc = json.loads(lines[0]); doc["game_id"] = "999"
    (tmp_path / "ledger" / "ledger.jsonl").write_text("\n".join([json.dumps(doc)] + lines[1:]) + "\n")
    with pytest.raises(ps.Refused) as exc:
        _manifest(w, ledger=tmp_path / "ledger")
    assert exc.value.code == ps.EXIT_INTEGRITY and "ledger" in exc.value.reason


def test_outcome_correction_versions_stay_distinguishable(tmp_path):
    w = _mw(tmp_path)
    gid = w.games[0]["game_id"]
    _, before = _manifest(w)
    assert before["outcomes"][gid]["correction_versions"] == 1 and before["outcomes"][gid]["corrected_athletes"] == []
    rec = json.loads(next((w.store / "predictions" / gid / "T-90").glob("*.json")).read_text())
    t30 = json.loads(next((w.store / "predictions" / gid / "T-30").glob("*.json")).read_text())
    tip = snaps.parse_time(rec["game"]["scheduled_tipoff_utc"])
    corrected = {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 11.0, "reb": 3.0, "ast": 2.0}
                 for p in rec["players"]}
    w.outcome(gid, tip, corrected, [rec["record_sha256"], t30["record_sha256"]], finalized=tip + timedelta(days=3))
    _, after = _manifest(w)
    assert after["outcomes"][gid]["correction_versions"] == 2
    assert after["outcomes"][gid]["corrected_athletes"]
    assert after["outcomes"][gid]["outcome_sha256"] != before["outcomes"][gid]["outcome_sha256"]
    assert after["manifest_sha256"] != before["manifest_sha256"]        # a new manifest, not a rewrite
    assert after["input_inventory"]["outcome_corrections"][gid] == 2


def test_label_and_pairing_evidence_is_preserved_in_the_manifest(tmp_path):
    w = _mw(tmp_path, labels="some")
    gid = w.games[0]["game_id"]
    def defects(rec):
        rec["players"][1]["subgroup_labels"]["labels"]["dnp_l10"] = "lots"       # invalid
        rec["players"][3]["paired_eligible"]["ast"] = False                      # contradictory
        reseal(rec)
    _drop(w, gid, "T-90", defects)
    _, m = _manifest(w)
    ev = m["windows"]["T-90"]
    statuses = ev["subgroup_label_status"]
    assert statuses[f"{gid}/{gid}001/T-90"] == "invalid"
    assert statuses[f"{gid}/{gid}000/T-90"] == "missing"            # labels="some": even players have none
    assert ev["endpoint_pairing"][f"{gid}/{gid}003/T-90"]["ast"] == "contradictory_flag"
    integ = ev["integrity"]
    assert integ["subgroup_labels"]["invalid_by_label"] == {"dnp_l10": 1}
    assert integ["paired_population"]["failures_by_reason"] == {"contradictory_flag": 1}
    assert integ["paired_population_disposition"]["counts"]["in_scored_population"] == 1
    assert m["unresolved_integrity_defects"] == []                   # it is gated, not unresolved


def test_terminal_and_unresolved_dispositions_cannot_swap_in_the_manifest(tmp_path):
    w = _mw(tmp_path)
    g = [x["game_id"] for x in w.games]
    defect = lambda rec: rec["players"][0]["paired_eligible"].update(ast=False) or reseal(rec)
    _replace(w, g[0], "T-90", defect)                 # outcome deleted below -> unresolved
    for f in (w.store / "outcomes" / g[0]).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()
    _replace(w, g[1], "T-90", defect)                 # outcome keeps the OLD sha -> terminal exclusion
    _, m = _manifest(w)
    disp = m["windows"]["T-90"]["integrity"]["paired_population_disposition"]
    assert disp["keys"]["unresolved"] == [f"{g[0]}/{g[0]}000/T-90"]
    assert disp["keys"]["legitimately_excluded"] == [f"{g[1]}/{g[1]}000/T-90"]
    assert disp["by_exclusion_reason"] == {"outcome_does_not_reference_record": 1, "outcome_pending": 1}
    assert m["unresolved_integrity_defects"] == [f"T-90:pairing_defect_unresolved:{g[0]}/{g[0]}000/T-90"]
    # the terminal reason is in the sealed vocabulary, so it can never be re-read as unresolved
    assert "outcome_does_not_reference_record" in m["vocabulary"]["terminal_exclusions"]
    assert "outcome_pending" not in m["vocabulary"]["terminal_exclusions"]


def test_status_seals_the_manifest_once_and_exposes_no_accuracy(tmp_path, capsys):
    w = _mw(tmp_path)
    code, s = run(w, "status", capsys)
    assert code == 0 and s["integrity_manifest"]["written"] is True
    path = Path(s["integrity_manifest"]["path"])
    man = json.loads(path.read_text())
    assert ps.verify_manifest(man) and man["manifest_sha256"] == s["integrity_manifest"]["manifest_sha256"]
    assert oct(path.stat().st_mode)[-3:] == "444"
    code, s2 = run(w, "status", capsys)                      # the same snapshot: not rewritten
    assert code == 0 and s2["integrity_manifest"]["written"] is False
    assert s2["integrity_manifest"]["manifest_sha256"] == s["integrity_manifest"]["manifest_sha256"]
    text = json.dumps(s2).lower() + json.dumps(man).lower()
    for word in ("rmse", "mae", "log_loss", "brier", "auc", "decile", "verdict", "degrad", "probability"):
        assert word not in text, word


def test_an_input_added_after_sealing_cannot_quietly_change_a_snapshot(tmp_path, capsys):
    w = _mw(tmp_path)
    code, s = run(w, "status", capsys)
    first = Path(s["integrity_manifest"]["path"])
    sealed, body = s["integrity_manifest"]["manifest_sha256"], first.read_text()
    gid = w.games[1]["game_id"]
    _drop(w, gid, "T-90", lambda rec: rec["players"][0].update(flags=["late"]) or reseal(rec))
    code, s2 = run(w, "status", capsys)                  # same as_of, new inputs -> a NEW snapshot file
    second = Path(s2["integrity_manifest"]["path"])
    assert code == 0 and second != first and s2["integrity_manifest"]["manifest_sha256"] != sealed
    assert first.exists() and first.read_text() == body          # the earlier evidence is untouched
    assert s2["integrity_manifest"]["input_inventory"]["entries_sha256"] != \
           s["integrity_manifest"]["input_inventory"]["entries_sha256"]
    assert len(ps.manifests_for(w.store)) == 2
    # the existing safeguards still come first: this world is not authorized to analyze at all
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(w.store, w.eligible, FREEZE, w.as_of, out_dir=tmp_path / "amb")
    assert exc.value.status == "analysis_not_authorized"


def test_analysis_reproduces_the_manifest_and_embeds_its_hash(go_world, tmp_path, capsys):
    code, s = run(go_world, "status", capsys)
    sealed = s["integrity_manifest"]["manifest_sha256"]
    r = ps.analyze(go_world.store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "m1")
    doc = json.loads(Path(r["analysis"]).read_text())
    im = doc["integrity_manifest"]
    assert r["verdict"] == "GO" and im["sha256"] == sealed          # independently rebuilt, byte-identical
    assert im["schema_version"] == "integrity-manifest-1"
    man = json.loads(Path(im["path"]).read_text())
    assert im["scored_observations"] == len(man["windows"]["T-90"]["admissible_keys"])
    assert im["scored_observations"] == doc["metrics"]["participation"]["n"]
    assert im["diagnostic_observations"] == len(man["windows"]["T-30"]["admissible_keys"]) == 0
    assert im["unresolved_integrity_defects"] == []
    assert doc["decision"]["subgroup_completeness"]["diagnostic_only"] == ["window (T-90, T-30)"]
    # a second analysis is still forbidden
    code, r2 = run(go_world, "analyze", capsys, out=tmp_path / "m1")
    assert (code, r2["status"]) == (ps.EXIT_ALREADY, "analysis_already_run")


def test_an_incorrect_sealed_manifest_prevents_any_statistical_analysis(go_world, tmp_path, capsys):
    """A sealed manifest that does not verify, or that disagrees with the rebuild, stops Stream A."""
    store = _fresh_copy(go_world, tmp_path / "copy")
    op = ps.operational(store, go_world.eligible, FREEZE, go_world.as_of, PROTOCOL, PROTOCOL_SHA)
    man = ps.build_manifest(op, PROTOCOL, PROTOCOL_SHA)
    path = ps.manifest_path(store, man["input_inventory"]["entries_sha256"])
    path.parent.mkdir(parents=True, exist_ok=True)

    def seal(doc):
        if path.exists():
            path.chmod(0o644)
        path.write_text(json.dumps(doc))

    # (a) a manifest whose body was edited after sealing
    seal({**man, "freeze_utc": "2020-01-01T00:00:00Z"})
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "x")
    assert exc.value.code == ps.EXIT_INTEGRITY and "does not verify" in exc.value.reason
    # (b) a validly sealed manifest that describes a different population than the rebuild
    other = json.loads(json.dumps({k: v for k, v in man.items() if k != "manifest_sha256"}))
    other["windows"]["T-90"]["admissible_keys"] = other["windows"]["T-90"]["admissible_keys"][:-1]
    other["manifest_sha256"] = ps.manifest_sha256(other)
    assert ps.verify_manifest(other)
    seal(other)
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "y")
    assert exc.value.code == ps.EXIT_INTEGRITY and "disagrees with the rebuilt evidence" in exc.value.reason
    assert not (tmp_path / "y").exists() and not (tmp_path / "x").exists()
    # (c) other sealed snapshots for the same as-of do NOT block: selection is by the pinned inventory
    ps.manifest_path(store, "f" * 64).write_text(json.dumps(man))
    seal(man)
    r = ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "w")
    assert r["verdict"] == "GO" and json.loads(Path(r["analysis"]).read_text())["integrity_manifest"]["sha256"] \
        == man["manifest_sha256"]


def test_an_ambiguous_inventory_refuses_the_analysis(go_world, tmp_path, capsys):
    store = _fresh_copy(go_world, tmp_path / "dup")
    gid = go_world.games[0]["game_id"]
    first = json.loads(next((store / "predictions" / gid / "T-90").glob("*.json")).read_text())
    dup = make_record(gid, snaps.parse_time(first["game"]["scheduled_tipoff_utc"]), first["players"])
    dup["snapshot"]["sha256"] = "other"
    dup["record_created_at_utc"] = iso(snaps.parse_time(first["record_created_at_utc"]) + timedelta(seconds=30))
    reseal(dup)
    write(store / "predictions" / gid / "T-90" / "z.json", dup)
    op = ps.operational(store, go_world.eligible, FREEZE, go_world.as_of, PROTOCOL, PROTOCOL_SHA)
    man = ps.build_manifest(op, PROTOCOL, PROTOCOL_SHA)
    assert man["input_inventory"]["ok"] is False
    assert any("duplicate_game_windows" in d for d in man["input_inventory"]["defects"])
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "z")
    assert exc.value.code == ps.EXIT_INTEGRITY and "input inventory not usable" in exc.value.reason


def test_the_existing_verdicts_survive_the_manifest(tmp_path, capsys):
    bad = World(tmp_path / "nogo", lgbm_noise=8.0, b8_noise=0.05, p_noise=0.2, b8_p_noise=0.01)
    code, r = run(bad, "analyze", capsys)
    assert code == 0 and r["verdict"] == "NO_GO"
    small = World(tmp_path / "inc", days=86, games_per_day=1, players=20)
    code, r = run(small, "analyze", capsys)
    assert code == 0 and r["verdict"] == "INCONCLUSIVE"
    for world in (bad, small):
        doc = json.loads(next((world.store / "analysis").glob("*.json")).read_text())
        man = json.loads(Path(doc["integrity_manifest"]["path"]).read_text())
        assert ps.verify_manifest(man) and man["manifest_sha256"] == doc["integrity_manifest"]["sha256"]


# ------------------------------------------------- step 8D.3E: manifest lifecycle over repeated cycles


def _fresh_copy(world, dest):
    """A copy of a world's store with no sealed manifests or pin: a store at the start of its life."""
    shutil.copytree(world.store, dest)
    shutil.rmtree(dest / "status", ignore_errors=True)
    return dest


def _index(world):
    p = world.store / "status" / ps.MANIFEST_INDEX
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _cycles(world, capsys, times):
    """Run `status` once per as-of, the way the cycle does (a fresh wall clock each run)."""
    out = []
    for t in times:
        code, s = run(world, "status", capsys, as_of=t)
        out.append((code, s))
    return out


def test_repeated_cycles_with_unchanged_inputs_seal_one_manifest(tmp_path, capsys):
    w = _mw(tmp_path)
    times = [w.as_of + timedelta(minutes=5 * k) for k in range(4)]
    runs = _cycles(w, capsys, times)
    assert all(code == 0 for code, _ in runs)
    paths = {s["integrity_manifest"]["path"] for _, s in runs}
    assert len(paths) == 1                                  # one snapshot, one manifest
    assert [s["integrity_manifest"]["written"] for _, s in runs] == [True, False, False, False]
    assert [s["integrity_manifest"].get("deduplicated") for _, s in runs][1:] == [True, True, True]
    assert len(list((w.store / "status").glob("integrity-*.json"))) == 1
    # every cycle is still recorded, append-only
    idx = _index(w)
    assert len(idx) == 4 and {x["inventory_sha256"] for x in idx} == {
        runs[0][1]["integrity_manifest"]["input_inventory"]["entries_sha256"]}
    assert [x["as_of_utc"] for x in idx] == [snaps.iso(t) for t in times]
    assert [x["sealed_now"] for x in idx] == [True, False, False, False]


def test_each_legitimate_arrival_seals_its_own_snapshot_and_keeps_the_earlier_ones(tmp_path, capsys):
    """Predictions, then a later outcome, then an ESPN correction: three snapshots, none overwritten."""
    w = World(tmp_path, days=4, games_per_day=1, players=6, windows=("T-90", "T-30"))
    g = [x["game_id"] for x in w.games]
    for f in (w.store / "outcomes" / g[0]).glob("*.json"):
        os.chmod(f, 0o644); f.unlink()                      # game 0 still in progress
    t0 = w.as_of
    code, s0 = run(w, "status", capsys, as_of=t0)
    assert s0["integrity"]["populations"]["outcome_pending"] == 6
    # a new prediction arrives (a fifth game's window)
    tip = snaps.parse_time(w.games[-1]["scheduled_tipoff_utc"]) + timedelta(days=1)
    w.games.append({"game_id": "409999", "scheduled_tipoff_utc": iso(tip), "season_type": 2})
    w.eligible.write_text(json.dumps(w.games))
    rec = make_record("409999", tip, json.loads(next((w.store / "predictions" / g[1] / "T-90")
                                                     .glob("*.json")).read_text())["players"])
    write(w.store / "predictions" / "409999" / "T-90" / "r.json", rec)
    code, s1 = run(w, "status", capsys, as_of=t0 + timedelta(minutes=5))
    # the pending outcome is finalized
    rec0 = json.loads(next((w.store / "predictions" / g[0] / "T-90").glob("*.json")).read_text())
    t30 = json.loads(next((w.store / "predictions" / g[0] / "T-30").glob("*.json")).read_text())
    tip0 = snaps.parse_time(rec0["game"]["scheduled_tipoff_utc"])
    labels = {p["athlete_id"]: {"label": "played", "minutes": 20.0, "pts": 9.0, "reb": 3.0, "ast": 2.0}
              for p in rec0["players"]}
    w.outcome(g[0], tip0, labels, [rec0["record_sha256"], t30["record_sha256"]], finalized=tip0 + timedelta(days=2))
    code, s2 = run(w, "status", capsys, as_of=t0 + timedelta(minutes=10))
    # g[0] is settled; the newly added game is now the pending one
    assert s2["integrity"]["outcome_availability"]["pending"] == ["409999"]
    # ESPN corrects it
    labels[rec0["players"][0]["athlete_id"]]["pts"] = 14.0
    w.outcome(g[0], tip0, labels, [rec0["record_sha256"], t30["record_sha256"]], finalized=tip0 + timedelta(days=3))
    code, s3 = run(w, "status", capsys, as_of=t0 + timedelta(minutes=15))
    assert code == 0
    seals = [s["integrity_manifest"] for s in (s0, s1, s2, s3)]
    assert all(x["written"] for x in seals)                           # four distinct snapshots
    assert len({x["path"] for x in seals}) == 4 and len({x["manifest_sha256"] for x in seals}) == 4
    assert len(list((w.store / "status").glob("integrity-*.json"))) == 4
    for x in seals:                                                   # every earlier manifest still verifies
        assert ps.verify_manifest(json.loads(Path(x["path"]).read_text()))
    # the correction is visible as a version, and the earlier snapshot still shows one version
    first = json.loads(Path(seals[2]["path"]).read_text())
    last = json.loads(Path(seals[3]["path"]).read_text())
    assert first["outcomes"][g[0]]["correction_versions"] == 1
    assert last["outcomes"][g[0]]["correction_versions"] == 2
    assert last["outcomes"][g[0]]["outcome_sha256"] != first["outcomes"][g[0]]["outcome_sha256"]
    assert [x["sealed_now"] for x in _index(w)] == [True] * 4


def test_several_manifests_under_one_as_of_do_not_block_the_analysis(go_world, tmp_path, capsys):
    """The blocking case: two status runs at the SAME as-of with different inputs. Analysis still runs."""
    store = _fresh_copy(go_world, tmp_path / "s")
    eligible, as_of = go_world.eligible, go_world.as_of
    a = ps.status(store, eligible, FREEZE, as_of)
    gid = go_world.games[0]["game_id"]
    f = next((store / "predictions" / gid / "T-90").glob("*.json"))
    rec = json.loads(f.read_text()); rec["players"][0]["flags"] = ["late"]; reseal(rec)
    os.chmod(f, 0o644); f.write_text(json.dumps(rec))
    b = ps.status(store, eligible, FREEZE, as_of)
    assert a["integrity_manifest"]["path"] != b["integrity_manifest"]["path"]
    assert len(ps.manifests_for(store)) == 2 and Path(a["integrity_manifest"]["path"]).exists()
    # the analysis selects the snapshot it rebuilds and pins it; the other manifest is left untouched
    r = ps.analyze(store, eligible, FREEZE, as_of, out_dir=tmp_path / "a")
    doc = json.loads(Path(r["analysis"]).read_text())
    assert r["verdict"] == "GO"
    assert doc["integrity_manifest"]["sha256"] == b["integrity_manifest"]["manifest_sha256"]
    assert Path(a["integrity_manifest"]["path"]).exists()
    pin = ps.read_pin(store)
    assert pin["manifest_sha256"] == b["integrity_manifest"]["manifest_sha256"]
    assert pin["as_of_utc"] == snaps.iso(as_of) and pin["scored_window"] == "T-90"


def test_finalize_pins_one_inventory_and_analysis_uses_exactly_it(go_world, tmp_path, capsys):
    store = _fresh_copy(go_world, tmp_path / "s")
    fin = ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of)
    assert fin["status"] == "ok" and fin["pinned_now"] is True
    assert fin["unresolved_integrity_defects"] == [] and fin["scored_observations"] > 4000
    assert fin["diagnostic_observations"] == 0                       # T-30 covered, and empty in this world
    pin = ps.read_pin(store)
    assert oct(ps.pin_path(store).stat().st_mode)[-3:] == "444"
    assert pin["inventory_sha256"] == fin["inventory_sha256"] and pin["diagnostic_window"] == "T-30"
    assert pin["protocol_sha256"] == PROTOCOL_SHA
    assert ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of)["pinned_now"] is False   # idempotent
    r = ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "a")
    doc = json.loads(Path(r["analysis"]).read_text())
    assert r["verdict"] == "GO" and doc["integrity_manifest"]["sha256"] == pin["manifest_sha256"]
    assert doc["integrity_manifest"]["input_inventory_sha256"] == pin["inventory_sha256"]
    assert doc["primary_window"] == "T-90"
    assert doc["decision"]["subgroup_completeness"]["diagnostic_only"] == ["window (T-90, T-30)"]
    code, r2 = run_in(store, go_world.eligible, "analyze", capsys, go_world.as_of, tmp_path / "a")
    assert (code, r2["status"]) == (ps.EXIT_ALREADY, "analysis_already_run")


def run_in(store, eligible, mode, capsys, as_of, out=None):
    args = [mode, "--store", str(store), "--eligible-games", str(eligible), "--freeze-utc", iso(FREEZE),
            "--as-of", iso(as_of)] + (["--out", str(out)] if out else [])
    code = ps.main(args)
    return code, json.loads(capsys.readouterr().out)


def test_inputs_changing_after_finalization_refuse_the_analysis(go_world, tmp_path, capsys):
    store = _fresh_copy(go_world, tmp_path / "s")
    ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of)
    gid = go_world.games[0]["game_id"]
    f = next((store / "predictions" / gid / "T-90").glob("*.json"))
    rec = json.loads(f.read_text()); rec["players"][0]["flags"] = ["changed"]; reseal(rec)
    os.chmod(f, 0o644); f.write_text(json.dumps(rec))
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "a")
    assert exc.value.code == ps.EXIT_INTEGRITY and "inputs changed after finalization" in exc.value.reason
    assert not (tmp_path / "a").exists()
    # the pinned as-of is the only one the analysis may score
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of + timedelta(hours=1), out_dir=tmp_path / "b")
    assert exc.value.code == ps.EXIT_INTEGRITY and "the pinned inventory is for as-of" in exc.value.reason
    # and a second, different inventory can never be pinned over the first
    with pytest.raises(ps.Refused) as exc:
        ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of)
    assert exc.value.code == ps.EXIT_INTEGRITY and "already pinned" in exc.value.reason


def test_a_tampered_pin_or_manifest_refuses_after_finalization(go_world, tmp_path):
    store = _fresh_copy(go_world, tmp_path / "s")
    fin = ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of)
    p = ps.pin_path(store)
    pin = json.loads(p.read_text())
    p.chmod(0o644); p.write_text(json.dumps({**pin, "manifest_sha256": "0" * 64}))
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "a")
    assert exc.value.code == ps.EXIT_INTEGRITY and "pinned manifest does not match" in exc.value.reason
    p.write_text(json.dumps({**pin, "protocol_sha256": "0" * 64}))
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "b")
    assert "finalized under another protocol" in exc.value.reason
    p.write_text(json.dumps(pin))
    man = Path(fin["manifest"])
    man.chmod(0o644)
    doc = json.loads(man.read_text()); doc["freeze_utc"] = "2020-01-01T00:00:00Z"
    man.write_text(json.dumps(doc))
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "c")
    assert exc.value.code == ps.EXIT_INTEGRITY and "does not verify" in exc.value.reason


def test_finalize_is_stream_b_only_and_refuses_bad_inventories(tmp_path, capsys):
    w = _mw(tmp_path)
    code, r = run_in(w.store, w.eligible, "finalize", capsys, w.as_of)
    assert code == 0 and r["status"] == "ok"
    text = json.dumps(r).lower()
    for word in ("rmse", "mae", "log_loss", "brier", "auc", "decile", "verdict", "degrad"):
        assert word not in text, word
    # an ambiguous inventory is refused before anything is pinned
    w2 = _mw(tmp_path / "dup")
    gid = w2.games[0]["game_id"]
    first = json.loads(next((w2.store / "predictions" / gid / "T-90").glob("*.json")).read_text())
    dup = make_record(gid, snaps.parse_time(first["game"]["scheduled_tipoff_utc"]), first["players"])
    dup["snapshot"]["sha256"] = "other"
    dup["record_created_at_utc"] = iso(snaps.parse_time(first["record_created_at_utc"]) + timedelta(seconds=30))
    reseal(dup)
    write(w2.store / "predictions" / gid / "T-90" / "z.json", dup)
    code, r2 = run_in(w2.store, w2.eligible, "finalize", capsys, w2.as_of)
    assert code == ps.EXIT_INTEGRITY and "input inventory not usable" in r2["reason"]
    assert ps.read_pin(w2.store) is None


def test_collection_continues_after_finalization_without_touching_the_pin(go_world, tmp_path, capsys):
    store = _fresh_copy(go_world, tmp_path / "s")
    fin = ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of)
    later = go_world.as_of + timedelta(hours=2)
    gid = go_world.games[1]["game_id"]
    f = next((store / "predictions" / gid / "T-90").glob("*.json"))
    rec = json.loads(f.read_text()); rec["players"][0]["flags"] = ["new"]; reseal(rec)
    os.chmod(f, 0o644); f.write_text(json.dumps(rec))
    s = ps.status(store, go_world.eligible, FREEZE, later)            # a later cycle seals its own snapshot
    assert s["status"] == "ok" and s["integrity_manifest"]["written"] is True
    assert s["integrity_manifest"]["manifest_sha256"] != fin["manifest_sha256"]
    assert s["integrity_manifest"]["final_inventory_pinned"] == fin["inventory_sha256"]
    pin_now = ps.read_pin(store)
    assert pin_now["manifest_sha256"] == fin["manifest_sha256"]       # the pin is untouched
    assert Path(fin["manifest"]).exists() and ps.verify_manifest(json.loads(Path(fin["manifest"]).read_text()))


# --------------------------------------- 8D.3E verification: a reused manifest must not alias another cycle


@pytest.mark.parametrize("gap,label", [(timedelta(minutes=5), "five minutes"),
                                       (timedelta(days=1), "a day boundary"),
                                       (timedelta(hours=23, minutes=59), "just under a day")])
def test_a_reused_manifest_is_exactly_the_evidence_of_the_cycle_that_reused_it(tmp_path, gap, label):
    """The regression this verification found: a clock-derived value in the body made the reused
    manifest state another cycle's `as_of` and `days_observed`."""
    w = _mw(tmp_path)
    first = ps.status(w.store, w.eligible, FREEZE, w.as_of)
    later_as_of = w.as_of + gap
    later = ps.status(w.store, w.eligible, FREEZE, later_as_of)
    a, b = first["integrity_manifest"], later["integrity_manifest"]
    assert (a["written"], b["written"]) == (True, False) and b["deduplicated"] is True
    assert a["path"] == b["path"] and a["manifest_sha256"] == b["manifest_sha256"]
    body = json.loads(Path(b["path"]).read_text())
    # the reused body makes NO claim about any cycle's clock, so it cannot misstate this one
    assert not [k for k in body if "as_of" in k or "days" in k]
    assert ps.verify_manifest(body) and body["manifest_sha256"] == b["manifest_sha256"]
    # the rebuild at the later as-of is byte-identical: the evidence really is the same
    op_later = ps.operational(w.store, w.eligible, FREEZE, later_as_of, PROTOCOL, PROTOCOL_SHA)
    assert pp.canonical(ps.build_manifest(op_later, PROTOCOL, PROTOCOL_SHA)) == pp.canonical(body)
    # each cycle's own clock, and the diagnostics derived from it, stay in the per-cycle record
    assert later["as_of_utc"] == snaps.iso(later_as_of) and later["as_of_utc"] != first["as_of_utc"]
    if gap >= timedelta(days=1):
        assert later["days_observed"] > first["days_observed"], label
    idx = _index(w)
    assert [x["as_of_utc"] for x in idx] == [snaps.iso(w.as_of), snaps.iso(later_as_of)]
    assert [x["sealed_now"] for x in idx] == [True, False]
    assert {x["manifest_sha256"] for x in idx} == {a["manifest_sha256"]}
    assert len(ps.manifests_for(w.store)) == 1


def test_a_changed_inventory_is_never_deduplicated_against_an_earlier_snapshot(tmp_path):
    w = _mw(tmp_path)
    first = ps.status(w.store, w.eligible, FREEZE, w.as_of)
    _drop(w, w.games[0]["game_id"], "T-90", lambda rec: rec["players"][0].update(flags=["x"]) or reseal(rec))
    later = ps.status(w.store, w.eligible, FREEZE, w.as_of + timedelta(minutes=5))
    a, b = first["integrity_manifest"], later["integrity_manifest"]
    assert b["written"] is True and b["deduplicated"] is False
    assert a["path"] != b["path"] and a["manifest_sha256"] != b["manifest_sha256"]
    assert Path(a["path"]).exists() and ps.verify_manifest(json.loads(Path(a["path"]).read_text()))
    assert len(ps.manifests_for(w.store)) == 2
    # the same inputs at a third time reuse the SECOND snapshot, not the first
    third = ps.status(w.store, w.eligible, FREEZE, w.as_of + timedelta(minutes=10))
    assert third["integrity_manifest"]["path"] == b["path"] and third["integrity_manifest"]["deduplicated"]


def test_as_of_sensitive_ledger_state_is_part_of_the_snapshot_identity(tmp_path):
    """Ledger completeness depends on the as-of, so it must change the inventory, never be aliased."""
    from backend.scripts import research_eligible_games as eg
    from backend.tests.test_eligible_games_ledger import Clock, ev, final
    w = _mw(tmp_path)
    ledger = eg.Ledger(tmp_path / "ledger", clock=Clock(w.as_of))
    by_date = defaultdict(list)
    for g in w.games:
        tip = snaps.parse_time(g["scheduled_tipoff_utc"])
        by_date[tip.astimezone(eg.EASTERN).strftime("%Y%m%d")].append(final(ev(g["game_id"], tip)))
    eg.scan(ledger, sorted(by_date), lambda d: {"events": list(by_date[d])})
    a = ps.status(w.store, None, FREEZE, w.as_of, ledger=tmp_path / "ledger")
    b = ps.status(w.store, None, FREEZE, w.as_of + timedelta(days=3), ledger=tmp_path / "ledger")
    la = json.loads(Path(a["integrity_manifest"]["path"]).read_text())["ledger"]
    lb = json.loads(Path(b["integrity_manifest"]["path"]).read_text())["ledger"]
    if la != lb:                                   # a later as-of leaves more dates unsettled-or-read
        assert a["integrity_manifest"]["path"] != b["integrity_manifest"]["path"]
        assert a["integrity_manifest"]["manifest_sha256"] != b["integrity_manifest"]["manifest_sha256"]
    else:
        assert a["integrity_manifest"]["manifest_sha256"] == b["integrity_manifest"]["manifest_sha256"]
    # whichever it is, the sealed ledger evidence matches what that snapshot's inventory covers
    for s in (a, b):
        body = json.loads(Path(s["integrity_manifest"]["path"]).read_text())
        assert body["input_inventory"]["entries_sha256"] == s["integrity_manifest"]["input_inventory"]["entries_sha256"]
        assert ps.verify_manifest(body)


def test_a_pin_can_only_name_the_snapshot_it_was_finalized_from(go_world, tmp_path):
    """Requirement 5: no accidental association between a pin and another sealed snapshot."""
    store = _fresh_copy(go_world, tmp_path / "s")
    # seal an EARLIER snapshot, then change the inputs and finalize the new one
    ps.status(store, go_world.eligible, FREEZE, go_world.as_of)
    before = ps.manifests_for(store)[0]
    gid = go_world.games[0]["game_id"]
    f = next((store / "predictions" / gid / "T-90").glob("*.json"))
    rec = json.loads(f.read_text()); rec["players"][0]["flags"] = ["later"]; reseal(rec)
    os.chmod(f, 0o644); f.write_text(json.dumps(rec))
    out = next((store / "outcomes" / gid).glob("*.json"))
    o = json.loads(out.read_text())
    o["prediction_record_sha256"] = sorted(set(o["prediction_record_sha256"]) | {rec["record_sha256"]})
    o["outcome_sha256"] = pp.hashlib.sha256(pp.canonical(
        {k: v for k, v in o.items() if k != "outcome_sha256"}).encode()).hexdigest()
    os.chmod(out, 0o644); out.write_text(json.dumps(o))
    fin = ps.finalize(store, go_world.eligible, FREEZE, go_world.as_of + timedelta(minutes=5))
    pin = ps.read_pin(store)
    assert len(ps.manifests_for(store)) == 2 and before.exists()
    # the pin names the finalized snapshot, by its own as-of, inventory and manifest hash
    assert Path(fin["manifest"]).name == ps.manifest_path(store, pin["inventory_sha256"]).name
    assert pin["as_of_utc"] == snaps.iso(go_world.as_of + timedelta(minutes=5))
    old = json.loads(before.read_text())
    assert pin["manifest_sha256"] != old["manifest_sha256"]
    assert pin["inventory_sha256"] != old["input_inventory"]["entries_sha256"]
    # the analysis must be run at the pinned as-of, and then scores the pinned snapshot alone
    with pytest.raises(ps.Refused) as exc:
        ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of, out_dir=tmp_path / "wrong")
    assert exc.value.code == ps.EXIT_INTEGRITY and "pinned inventory is for as-of" in exc.value.reason
    r = ps.analyze(store, go_world.eligible, FREEZE, go_world.as_of + timedelta(minutes=5),
                   out_dir=tmp_path / "right")
    doc = json.loads(Path(r["analysis"]).read_text())
    assert doc["integrity_manifest"]["sha256"] == pin["manifest_sha256"]
    assert doc["integrity_manifest"]["input_inventory_sha256"] == pin["inventory_sha256"]
    assert before.exists() and ps.verify_manifest(json.loads(before.read_text()))
