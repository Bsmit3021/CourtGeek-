"""Scheduled Forecast Lab publisher: pregame-only issuance, immutable snapshots, fail-closed."""
import gzip
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend.scripts import publish_forecast_lab as pfl
from backend.services.research import beta_forecast as bf

NOW = datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc)


def _wh(tmp_path, scheduled=()):
    p = tmp_path / "wh.sqlite"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE IF NOT EXISTS scheduled_games (game_id TEXT, date_utc TEXT)")
    c.executemany("INSERT INTO scheduled_games VALUES (?, ?)", scheduled)
    c.commit()
    c.close()
    return p


def _game(gid, tip, now, freshness=None):
    cell = bf.stat_cell(20.0, None)
    return {"game_id": gid, "fixture": "A @ B", "home": "B", "away": "A", "tipoff_utc": bf.snaps.iso(tip),
            "freshness": freshness if freshness is not None else {}, "timing": bf.issuance(tip, now),
            "players": [{"athlete_id": "1", "name": "P", "team": "A", "opponent": "B", "participation": 0.9,
                         "minutes": cell, "stats": {s: cell for s in bf.STATS}, "baseline_8b": {}, "reasons": []}]}


def _fake(tips, freshness=None):
    def forecast(warehouse, *, now):
        games = [_game(gid, tip, now, (freshness or {}).get(gid)) for gid, tip in tips]
        doc = {"schema_version": bf.SCHEMA, "label": bf.LABEL, "disclaimer": bf.DISCLAIMER,
               "not_validated": bf.NOT_VALIDATED, "generated_at_utc": bf.snaps.iso(now),
               "warehouse_sha256": "a" * 64, "model_provenance": {}, "gate": {"permitted": True},
               "quarantine": {}, "counts": {}, "games": games}
        doc["forecast_sha256"] = bf.forecast_sha256(doc)
        return doc
    return forecast


def _run(tmp_path, now, tips, wh=None, freshness=None):
    return pfl.publish(wh or _wh(tmp_path), now=now, lab=tmp_path / "lab.json",
                       snapshots=tmp_path / "snaps", forecast=_fake(tips, freshness))


def test_issues_only_games_inside_the_lead_window_before_tipoff(tmp_path):
    tips = [("soon", NOW + timedelta(minutes=60)), ("beyond", NOW + pfl.LEAD + timedelta(hours=1)),
            ("started", NOW - timedelta(minutes=10))]
    out = _run(tmp_path, NOW, tips)
    assert out["new_pregame_games"] == ["soon"]
    lab = json.loads((tmp_path / "lab.json").read_text())
    assert [g["game_id"] for g in lab["games"]] == ["soon"]
    assert lab["games"][0]["timing"]["mode"] == bf.PREGAME and lab["counts"]["late_issued_games"] == 0
    assert lab["forecast_sha256"] == bf.forecast_sha256(lab)


def test_one_run_covers_a_whole_evening_slate(tmp_path):
    """A scheduled run arriving hours late still issues every game of the day, each before tip-off."""
    tips = [(f"g{h}", NOW + timedelta(hours=h)) for h in (3, 6, 9, 12)]
    out = _run(tmp_path, NOW, tips)
    assert sorted(out["new_pregame_games"]) == ["g12", "g3", "g6", "g9"]
    lab = json.loads((tmp_path / "lab.json").read_text())
    assert lab["counts"]["pregame_games"] == 4 and lab["counts"]["late_issued_games"] == 0
    assert all(g["timing"]["minutes_before_tipoff"] > 0 for g in lab["games"])


def test_a_game_is_issued_once_and_its_snapshot_is_never_rewritten(tmp_path):
    tips = [("g1", NOW + timedelta(minutes=60))]
    _run(tmp_path, NOW, tips)
    (snap,) = (tmp_path / "snaps").iterdir()
    first = json.loads((tmp_path / "lab.json").read_text())["games"][0]
    out = _run(tmp_path, NOW + timedelta(minutes=30), tips)
    assert out == {"status": "unchanged", "new_pregame_games": [], "deferred_stale_games": []}
    assert list((tmp_path / "snaps").iterdir()) == [snap]
    # after tip-off the original pregame issuance stays, with its original timestamp
    _run(tmp_path, NOW + timedelta(hours=2), tips + [("g2", NOW + timedelta(hours=3))])
    games = {g["game_id"]: g for g in json.loads((tmp_path / "lab.json").read_text())["games"]}
    assert games["g1"]["timing"] == first["timing"]
    assert games["g1"]["snapshot"]["file"].endswith(snap.name)
    saved = json.loads(gzip.decompress(snap.read_bytes()))
    assert [g["game_id"] for g in saved["games"]] == ["g1"] and bf.verify(saved)
    with pytest.raises(FileExistsError):
        pfl.write_snapshot(saved, tmp_path / "snaps")


def test_old_games_leave_the_view_but_not_the_archive(tmp_path):
    _run(tmp_path, NOW, [("g1", NOW + timedelta(minutes=60))])
    _run(tmp_path, NOW + timedelta(hours=40), [("g9", NOW + timedelta(hours=41))])
    lab = json.loads((tmp_path / "lab.json").read_text())
    assert [g["game_id"] for g in lab["games"]] == ["g9"]
    assert len(list((tmp_path / "snaps").iterdir())) == 2


def test_refuses_a_stale_or_missing_warehouse_and_publishes_nothing(tmp_path):
    stale = _wh(tmp_path, [("old", (NOW - timedelta(hours=40)).isoformat())])
    with pytest.raises(pfl.Refused, match="stale"):
        _run(tmp_path, NOW, [("g1", NOW + timedelta(minutes=60))], wh=stale)
    with pytest.raises(pfl.Refused, match="not found"):
        _run(tmp_path, NOW, [], wh=tmp_path / "missing.sqlite")
    assert not (tmp_path / "lab.json").exists() and not (tmp_path / "snaps").exists()


def test_a_refused_gate_publishes_nothing(tmp_path):
    def refuse(warehouse, *, now):
        raise bf.GateRefused("uncovered finding")
    with pytest.raises(bf.GateRefused):
        pfl.publish(_wh(tmp_path), now=NOW, lab=tmp_path / "lab.json", snapshots=tmp_path / "s", forecast=refuse)
    assert not (tmp_path / "lab.json").exists()


STALE = {"A": "usable", "B": "stale"}
FRESH = {"A": "usable", "B": "usable"}


def test_a_game_the_warehouse_is_behind_on_is_held_for_a_later_run(tmp_path):
    """Issuance is write-once, so a stale one is spent for good; wait while there is time.

    On 2026-11-29 ORL @ DET was issued at 11:47Z with 19 of 36 PTS estimates withheld as
    `opponent_history_stale`. The refresh that settled Orlando's previous game landed at 18:12Z,
    six hours before tip-off -- too late, because the issuance was already sealed.
    """
    tips = [("stale", NOW + timedelta(hours=8)), ("fresh", NOW + timedelta(hours=8))]
    out = _run(tmp_path, NOW, tips, freshness={"stale": STALE, "fresh": FRESH})
    assert out["new_pregame_games"] == ["fresh"] and out["deferred_stale_games"] == ["stale"]
    assert [g["game_id"] for g in json.loads((tmp_path / "lab.json").read_text())["games"]] == ["fresh"]


def test_a_refreshed_warehouse_issues_the_held_game_whole(tmp_path):
    tips = [("g1", NOW + timedelta(hours=8))]
    assert _run(tmp_path, NOW, tips, freshness={"g1": STALE})["deferred_stale_games"] == ["g1"]
    out = _run(tmp_path, NOW + timedelta(hours=1), tips, freshness={"g1": FRESH})
    assert out["new_pregame_games"] == ["g1"] and out["deferred_stale_games"] == []
    lab = json.loads((tmp_path / "lab.json").read_text())
    assert lab["games"][0]["freshness"] == FRESH


def test_close_to_tip_off_it_is_issued_anyway_with_its_abstentions(tmp_path):
    """A degraded pregame forecast beats none at all, and every cell says why."""
    tips = [("g1", NOW + pfl.DEFER_STALE_UNTIL - timedelta(minutes=1))]
    out = _run(tmp_path, NOW, tips, freshness={"g1": STALE})
    assert out["new_pregame_games"] == ["g1"] and out["deferred_stale_games"] == []
    lab = json.loads((tmp_path / "lab.json").read_text())
    assert lab["games"][0]["freshness"] == STALE


def test_a_team_whose_history_never_settles_is_still_issued_before_tip_off(tmp_path):
    """Deferring must never silently drop a game: a legitimate abstention is still published."""
    tips = [("g1", NOW + timedelta(hours=8))]
    assert _run(tmp_path, NOW, tips, freshness={"g1": STALE})["deferred_stale_games"] == ["g1"]
    late = NOW + timedelta(hours=6)
    assert _run(tmp_path, late, tips, freshness={"g1": STALE})["new_pregame_games"] == ["g1"]


def test_behind_names_every_team_that_is_not_usable(tmp_path):
    g = _game("g1", NOW + timedelta(hours=1), NOW, {"A": "missing", "B": "usable", "C": "unknown"})
    assert pfl.behind(g) == ["A", "C"]
    assert pfl.behind(_game("g1", NOW + timedelta(hours=1), NOW, FRESH)) == []
    assert pfl.behind(_game("g1", NOW + timedelta(hours=1), NOW)) == []

