"""Forecast Lab evaluation: pregame-only, played-only, paired against 8B, no look-ahead."""
import gzip
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend.scripts import evaluate_forecast_lab as ev
from backend.services.research import beta_forecast as bf

TIP = datetime(2026, 11, 18, 0, 30, tzinfo=timezone.utc)
ISSUED = TIP - timedelta(hours=3)


def _player(aid, pts, reb, ast, base=None):
    cell = lambda v: bf.stat_cell(v, None) if v is not None else bf.stat_cell(None, "conditional_ineligible")
    return {"athlete_id": aid, "name": f"P{aid}", "team": "A", "opponent": "B", "participation": 0.9,
            "minutes": bf.stat_cell(30.0, None), "stats": {"pts": cell(pts), "reb": cell(reb), "ast": cell(ast)},
            "baseline_8b": base or {}, "reasons": []}


def _doc(players, *, gid="g1", mode=bf.PREGAME, issued=ISSUED, tip=TIP):
    timing = bf.issuance(tip, issued)
    if mode != timing["mode"]:                      # force a late label for the exclusion test
        timing = {**timing, "mode": mode, "authentic_pregame": mode == bf.PREGAME}
    doc = {"schema_version": bf.SCHEMA, "label": bf.LABEL, "disclaimer": bf.DISCLAIMER,
           "not_validated": bf.NOT_VALIDATED, "generated_at_utc": bf.snaps.iso(issued),
           "warehouse_sha256": "a" * 64, "model_provenance": {}, "gate": {}, "quarantine": {},
           "counts": {}, "games": [{"game_id": gid, "fixture": "A @ B", "home": "B", "away": "A",
                                    "tipoff_utc": bf.snaps.iso(tip), "freshness": {},
                                    "timing": timing, "players": players}]}
    doc["forecast_sha256"] = bf.forecast_sha256(doc)
    return doc


def _snap(tmp_path, *docs):
    d = tmp_path / "snaps"
    d.mkdir(exist_ok=True)
    for i, doc in enumerate(docs):
        (d / f"2026111{i}T000000Z-{i:012d}.json.gz").write_bytes(
            gzip.compress(json.dumps(doc).encode(), mtime=0))
    return d


def _wh(tmp_path, *, final=("g1",), lines=()):
    p = tmp_path / "wh.sqlite"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE IF NOT EXISTS games (game_id TEXT, date_utc TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS courtgeek_player_games (game_id TEXT, provider TEXT, "
              "athlete_id TEXT, did_not_play INT, minutes REAL, pts REAL, reb REAL, ast REAL)")
    c.executemany("INSERT INTO games VALUES (?, ?)", [(g, "2026-11-18T00:30:00+00:00") for g in final])
    c.executemany("INSERT INTO courtgeek_player_games VALUES (?,'espn',?,?,?,?,?,?)", lines)
    c.commit()
    c.close()
    return p


def test_scores_shown_pregame_cells_against_final_lines(tmp_path):
    snaps = _snap(tmp_path, _doc([_player("1", 20.0, 5.0, 4.0, {"pts": 18.0, "reb": 6.0, "ast": 3.0})]))
    wh = _wh(tmp_path, lines=[("g1", "1", 0, 32.0, 24.0, 4.0, 5.0)])
    out = ev.evaluate(wh, snapshots=snaps)
    assert out["coverage"]["games_scored"] == 1 and out["coverage"]["games_pending"] == 0
    assert out["coverage"]["stat_cells_scored"] == 3
    pts = out["overall"]["pts"]["model"]
    assert pts == {"n": 1, "mae": 4.0, "rmse": 4.0, "bias": -4.0}   # 20 forecast, 24 actual
    assert out["overall"]["reb"]["model"]["bias"] == 1.0            # 5 forecast, 4 actual
    # the 8B baseline is scored on the same key
    assert out["overall"]["pts"]["paired_sample"] == {
        "n": 1, "model_rows_without_baseline": 0,
        "model": {"n": 1, "mae": 4.0, "rmse": 4.0, "bias": -4.0},
        "baseline_8b": {"n": 1, "mae": 6.0, "rmse": 6.0, "bias": -6.0}}


def test_reports_unfinished_games_instead_of_scoring_them(tmp_path):
    snaps = _snap(tmp_path, _doc([_player("1", 20.0, 5.0, 4.0)]))
    out = ev.evaluate(_wh(tmp_path, final=()), snapshots=snaps)
    assert out["coverage"] == {"games_issued_pregame": 1, "games_final": 0,
                               "games_awaiting_box_scores": 0, "games_scored": 0,
                               "games_pending": 1, "stat_cells_issued": 0, "stat_cells_scored": 0}
    assert out["pending_games"][0]["game_id"] == "g1"
    assert out["pending_games"][0]["reason"] == "game_not_final"
    assert out["overall"]["pts"]["model"]["mae"] is None


def test_excludes_late_issued_games_and_duplicate_issuances(tmp_path):
    late = _doc([_player("1", 20.0, 5.0, 4.0)], gid="late", mode=bf.LATE)
    first = _doc([_player("1", 20.0, 5.0, 4.0)])
    again = _doc([_player("1", 99.0, 9.0, 9.0)], issued=ISSUED + timedelta(minutes=30))
    snaps = _snap(tmp_path, late, first, again)
    wh = _wh(tmp_path, final=("g1", "late"), lines=[("g1", "1", 0, 30.0, 24.0, 4.0, 5.0),
                                                    ("late", "1", 0, 30.0, 24.0, 4.0, 5.0)])
    out = ev.evaluate(wh, snapshots=snaps)
    reasons = {e["reason"] for e in out["excluded_games"]}
    assert reasons == {"late_issued_estimate", "duplicate_issuance"}
    assert out["coverage"]["games_scored"] == 1
    assert out["overall"]["pts"]["model"]["n"] == 1          # the second issuance never scores
    assert out["overall"]["pts"]["model"]["bias"] == -4.0    # and the earliest one is what scored


def test_excludes_dnp_withheld_and_missing_lines_with_reasons(tmp_path):
    players = [_player("played", 20.0, 5.0, 4.0), _player("dnp", 10.0, 2.0, 2.0),
               _player("absent", 11.0, 3.0, 3.0), _player("withheld", None, None, None),
               _player("null_reb", 12.0, 4.0, 3.0)]
    snaps = _snap(tmp_path, _doc(players))
    wh = _wh(tmp_path, lines=[("g1", "played", 0, 30.0, 24.0, 4.0, 5.0),
                              ("g1", "dnp", 1, None, None, None, None),
                              ("g1", "null_reb", 0, 20.0, 10.0, None, 2.0)])
    out = ev.evaluate(wh, snapshots=snaps)
    assert out["excluded_cells"] == {"all_stats_withheld": 1, "did_not_play": 1,
                                     "no_box_score_line": 1, "null_observed_reb": 1}
    assert out["overall"]["pts"]["model"]["n"] == 2          # played + null_reb keep their PTS
    assert out["overall"]["reb"]["model"]["n"] == 1
    assert out["coverage"]["stat_cells_issued"] == 12        # 4 players x 3, the withheld one aside


def test_refuses_a_tampered_snapshot_and_a_missing_warehouse(tmp_path):
    doc = _doc([_player("1", 20.0, 5.0, 4.0)])
    doc["games"][0]["players"][0]["stats"]["pts"]["value"] = 1.0      # hash no longer matches
    with pytest.raises(ev.Refused, match="does not verify"):
        ev.evaluate(_wh(tmp_path), snapshots=_snap(tmp_path, doc))
    with pytest.raises(ev.Refused, match="not found"):
        ev.evaluate(tmp_path / "missing.sqlite", snapshots=_snap(tmp_path, _doc([_player("1", 1.0, 1.0, 1.0)])))


def test_a_final_game_without_box_score_lines_is_pending_not_scored(tmp_path):
    """`games` carries the final score; the per-player lines load separately and may lag."""
    snaps = _snap(tmp_path, _doc([_player("1", 20.0, 5.0, 4.0)]))
    out = ev.evaluate(_wh(tmp_path, final=("g1",), lines=()), snapshots=snaps)
    assert out["coverage"]["games_final"] == 1
    assert out["coverage"]["games_awaiting_box_scores"] == 1
    assert out["coverage"]["games_scored"] == 0 and out["per_game"] == {}
    assert out["pending_games"][0]["reason"] == "awaiting_box_scores"
    assert out["coverage"]["stat_cells_issued"] == 0          # nothing counted against coverage
    assert out["excluded_cells"] == {}                        # and no spurious no_box_score_line
    assert out["overall"]["pts"]["model"] == {"n": 0, "mae": None, "rmse": None, "bias": None}


def test_the_earliest_issuance_scores_whatever_order_the_snapshots_load_in(tmp_path):
    early = _doc([_player("1", 20.0, 5.0, 4.0)])
    later = _doc([_player("1", 99.0, 9.0, 9.0)], issued=ISSUED + timedelta(minutes=30))
    # the later issuance is the first file on disk: only the archive's own stamps decide
    snaps = _snap(tmp_path, later, early)
    out = ev.evaluate(_wh(tmp_path, lines=[("g1", "1", 0, 30.0, 24.0, 4.0, 5.0)]), snapshots=snaps)
    assert out["overall"]["pts"]["model"]["bias"] == -4.0      # 20 scored, not 99
    (dup,) = out["excluded_games"]
    assert dup["reason"] == "duplicate_issuance"
    assert dup["issued_at_utc"] == bf.snaps.iso(ISSUED + timedelta(minutes=30))


def test_no_look_ahead_every_scored_game_was_issued_before_tipoff(tmp_path):
    snaps = _snap(tmp_path, _doc([_player("1", 20.0, 5.0, 4.0)]))
    out = ev.evaluate(_wh(tmp_path, lines=[("g1", "1", 0, 30.0, 24.0, 4.0, 5.0)]), snapshots=snaps)
    g = out["per_game"]["g1"]
    assert g["issued_at_utc"] < g["tipoff_utc"] and g["minutes_before_tipoff"] == 180.0
