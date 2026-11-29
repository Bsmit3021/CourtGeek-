"""Beta Forecast Lab generator: real frozen-model estimates for an upcoming slate. RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_beta_forecast --warehouse WH.sqlite --out FILE.json

Reads only existing published artifacts: the warehouse (scheduled games + history) and the committed
roster index (`backend/data/courtgeek/roster_index.json`, published daily). No network request is
made, no model is refit, and no frozen research record is written — the output is the isolated
`beta-forecast-1` display artifact.

The narrow research gate (`beta_forecast.research_gate`) runs first and refuses unless every
integrity failure is a reconciliation failure fully covered by the quarantine. The original
validator is unchanged and still reports every discrepancy.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_pregame_inference as inf  # noqa: E402
from backend.scripts import research_warehouse_topup as rt  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import beta_forecast as bf  # noqa: E402
from backend.services.research import forecast_quarantine as fq  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.services.research import player_pipeline_readiness as prr  # noqa: E402
from backend.services.research import player_stats_lgbm as ps_  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import warehouse_topup as wt  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

ROSTER_INDEX = ROOT / "backend/data/courtgeek/roster_index.json"
HORIZON = timedelta(hours=14)


def rosters_by_espn_team(path: Path = ROSTER_INDEX) -> Dict[str, List[Dict[str, str]]]:
    """Verified pregame rosters from the committed daily artifact. Never assumes a player is active."""
    doc = json.loads(Path(path).read_text())
    fields = doc["fields"]
    ix = {name: k for k, name in enumerate(fields)}
    out: Dict[str, List[Dict[str, str]]] = {}
    for row in doc["players"]:
        team = str(row[ix["team_id"]]) if "team_id" in ix else str(row[2])
        out.setdefault(team, []).append({"athlete_id": str(row[ix.get("athlete_id", 0)]),
                                          "name": str(row[ix.get("name", 1)])})
    return {"retrieved_at": doc.get("retrieved_at"), "teams": out}  # type: ignore[return-value]


def team_schedules(conn) -> Dict[int, List[Dict[str, Any]]]:
    """Per-team schedule in `schedule_games` shape, from the warehouse alone.

    Completed games come from `games` and upcoming ones from `scheduled_games`. **Limitation,
    recorded in the artifact:** because the completed half is read from the same table the freshness
    check looks games up in, the check's "missing game" arm cannot fire offline. Its "stale" arm is
    unaffected and still meaningful — `games` and `courtgeek_player_games` are written by different
    ingest paths, which is exactly the 8D.3E failure mode (a completed game with no player rows).
    """
    out: Dict[int, List[Dict[str, Any]]] = {}
    for gid, date_utc, home, away, stype in conn.execute(
            "SELECT game_id, date_utc, home_team_id, away_team_id, season_type FROM games "
            "WHERE season = 2027"):
        row = {"game_id": str(gid), "start": pf.parse_time(date_utc), "state": "post",
               "status_name": "STATUS_FINAL", "season_type": int(stype)}
        for t in (int(home), int(away)):
            out.setdefault(t, []).append(row)
    for gid, date_utc, home, away, stype in conn.execute(
            "SELECT game_id, date_utc, home_team_id, away_team_id, season_type FROM scheduled_games"):
        row = {"game_id": str(gid), "start": pf.parse_time(date_utc), "state": "pre",
               "status_name": "STATUS_SCHEDULED", "season_type": int(stype)}
        for t in (int(home), int(away)):
            out.setdefault(t, []).append(row)
    for rows in out.values():
        rows.sort(key=lambda r: (r["start"], r["game_id"]))
    return out


def upcoming(conn, now: datetime, horizon: timedelta = HORIZON) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT game_id, date_utc, home_team_id, away_team_id FROM scheduled_games "
                        "WHERE date_utc >= ? AND date_utc < ? ORDER BY date_utc, game_id",
                        ((now - timedelta(hours=4)).isoformat(), (now + horizon).isoformat())).fetchall()
    return [{"game_id": str(r[0]), "tipoff": pf.parse_time(r[1]),
             "home": int(r[2]), "away": int(r[3])} for r in rows]


def forecast(warehouse: Path, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    validation = wt.validate(warehouse, rt.validator())
    quarantine = fq.from_findings(validation["team_game_findings"])
    gate = bf.research_gate(validation, quarantine)          # raises GateRefused

    wh = inf.load_warehouse(warehouse, json.loads(v.COVERAGE_MANIFEST.read_text()),
                            pe.load_correction_specs())
    games_ix, fixtures = wh["opponent"]
    clean = fq.apply_to_opponent_games(games_ix, fixtures, quarantine, wh["espn_to_wh"])
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], (clean, fixtures),
                            wh["rows"], wh["espn_to_wh"])
    models, frozen = inf.frozen_models()

    roster = rosters_by_espn_team()
    conn = sqlite3.connect(f"file:{Path(warehouse).resolve()}?immutable=1", uri=True)
    try:
        abbr = {int(r[0]): r[1] for r in conn.execute("SELECT team_id, abbreviation FROM teams")}
        espn_of = {int(r[1]): str(r[0]) for r in conn.execute(
            "SELECT espn_id, team_id FROM teams WHERE espn_id IS NOT NULL")}
        slate = upcoming(conn, now)
        schedules = team_schedules(conn)
    finally:
        conn.close()

    out_games = []
    for g in slate:
        tip = g["tipoff"]
        cutoff, usable = tip, tip - pf.POSTGAME_LAG
        fresh = {t: pi.team_freshness(espn_of.get(t), schedules.get(t), hist, cutoff)
                 for t in (g["home"], g["away"])}
        players: List[Dict[str, Any]] = []
        for team, opp in ((g["home"], g["away"]), (g["away"], g["home"])):
            et = espn_of.get(team)
            q_reason = fq.stats_block_reason(team=team, opponent=opp, cutoff=usable,
                                             games=hist.team_games, quarantine=quarantine,
                                             espn_to_wh=hist.espn_to_wh)
            for member in roster["teams"].get(str(et), []):
                players.append(_player(models, frozen, hist, g, team, opp, member, abbr, fresh, q_reason,
                                       cutoff, usable))
        out_games.append({"game_id": g["game_id"], "tipoff_utc": pi.snaps.iso(tip),
                          "fixture": f"{abbr.get(g['away'])} @ {abbr.get(g['home'])}",
                          "home": abbr.get(g["home"]), "away": abbr.get(g["away"]),
                          "freshness": {abbr.get(t, t): s["status"] for t, s in fresh.items()},
                          "timing": bf.issuance(tip, now),
                          "players": sorted(players, key=lambda p: (p["stats"]["pts"]["value"] is None,
                                                                    -(p["stats"]["pts"]["value"] or 0),
                                                                    p["athlete_id"]))})
    provenance = {"inference_version": pi.VERSION, "model_hashes": frozen["hashes"],
                  "baseline_8b_selection": frozen["baseline_8b_selection"],
                  "roster_index_retrieved_at": roster["retrieved_at"],
                  "feature_cutoff_rule": "tip-off minus the 4 h post-game lag; no statistic of the "
                                         "forecast game is read",
                  "evaluation_verdict": "8D.1 INCONCLUSIVE",
                  "freshness_source": "warehouse-derived schedule; the freshness check's "
                                      "'missing game' arm is not exercised offline (see "
                                      "team_schedules), its 'stale rows' arm is",
                  "intervals": interval_provenance(frozen)}
    return bf.build(games=out_games, issued_at=now, warehouse_sha256=wh["sha256"],
                    model_provenance=provenance, gate=gate, quarantine=quarantine)


def interval_provenance(frozen: Dict[str, Any]) -> Dict[str, Any]:
    """What the interval bounds in this artifact are, recorded once for the whole run.

    Every field comes from `pregame_inference.verify_intervals`, which refuses to return anything
    unless intervals.json hashes to what the frozen prospective protocol and the 8D.2
    artifact_hashes.json both declare, the protocol hashes to its own PROTOCOL_SHA256 file, the
    protocol's offsets equal the source's for the frozen method, and every offset pair is
    symmetric, finite and widens with the level. The per-cell blocks carry only bounds and their
    nominal level, so this is the single place the method and its provenance are stated.
    """
    cal = (frozen or {}).get("intervals")
    if not cal:
        return {"status": "unavailable",
                "reason": "the frozen 8D.2 interval calibration was not loaded for this run"}
    return {"status": "available", "levels": list(bf.INTERVAL_LEVELS),
            "stats": list(bf.INTERVAL_STATS),
            "method": cal["method"], "calibration_version": cal["calibration_version"],
            "artifact": cal["artifact"], "artifact_sha256": cal["artifact_sha256"],
            "prospective_protocol_sha256": cal["prospective_protocol_sha256"],
            "postprocessing": cal["postprocessing"],
            "target_definition": pi.INTERVAL_NOTE,
            "unconditional": dict(pi.UNCONDITIONAL_INTERVALS),
            "coverage_claim": bf.INTERVAL_NOTICE}


def _player(models, frozen, hist, g, team, opp, member, abbr, fresh, q_reason, cutoff,
            usable) -> Dict[str, Any]:
    aid = member["athlete_id"]
    base = {"athlete_id": aid, "name": member["name"], "team": abbr.get(team, str(team)),
            "opponent": abbr.get(opp, str(opp))}
    calibration = (frozen or {}).get("intervals")
    try:
        item = pi.assemble(aid, team, opp, g["game_id"], g["home"], g["away"], g["tipoff"], 2,
                           hist, cutoff)
    except Exception as exc:                                   # no usable history for this athlete
        reason = f"no_history:{type(exc).__name__}"
        none_iv = pi.conditional_intervals(calibration, {})     # abstains, with its own reason
        return {**base, "participation": None,
                "minutes": bf.stat_cell(None, reason, bf.interval_cell(none_iv.get("minutes"))),
                "stats": {s: bf.stat_cell(None, reason, bf.interval_cell(none_iv.get(s)))
                          for s in bf.STATS},
                "baseline_8b": {}, "reasons": [reason]}
    s = item.sample
    reasons: List[str] = []
    part_ok = not (set(s.window_reasons[10]) & pb.WINDOW_DEFECTS) and (s.features["listed_last_10"] or 0) >= 1
    cond_ok = s.window_ok(10)
    opp_fresh = fresh[opp]["status"]
    stats_ok = cond_ok and opp_fresh == "usable" and q_reason is None

    participation = None
    if part_ok:
        participation = round(float(prr.participation_lgbm(models, [item])[0]), 4)
    else:
        reasons.append("participation_ineligible:" + "+".join(sorted(set(s.window_reasons[10])) or ["no_earlier_listing"]))

    minutes_reason = "conditional_ineligible:" + "+".join(sorted(s.window_reasons[10]))
    mins = None
    if cond_ok:
        mins = float(models.minutes.predict([item])[0])

    values: Dict[str, Optional[float]] = {st: None for st in bf.STATS}
    why = None
    if stats_ok:
        extra = {item.key: {"pred_minutes_lgbm": mins,
                            "pred_minutes_blend": float(ps_.apply_blend(models.blend_weights, [item])[0]),
                            **s.features_opponent}}
        for st in bf.STATS:
            values[st] = float(models.stats[st].predict([item], extra)[0])
    else:
        why = (q_reason if q_reason is not None else
               f"opponent_history_{opp_fresh}" if opp_fresh != "usable" else
               "conditional_ineligible:" + "+".join(sorted(s.window_reasons[10])))
        reasons.append(f"stats_withheld:{why}")

    # The frozen 8D.2 offsets are calibrated on exactly these conditional points, and
    # `pregame_inference.LGBM_NAMES` is the naming that ties the two together: minutes is the
    # 8C.1 L1 conditional median, PTS/REB/AST the 8C.2 conditional point, each predicted here by
    # the same frozen booster with the same `extra` block as `pregame_inference.predict_game`
    # builds. `conditional_intervals` verified the offsets against the prospective protocol and
    # the 8D.2 artifact hashes when `frozen_models()` loaded them, applies the 8D.2
    # post-processing, and refuses anything that breaks the invariants. The unrounded point goes
    # in, so the bounds are not derived from a display value. Only a point actually predicted is
    # named, so a stat that abstained arrives absent and comes back abstained -- never a bound
    # around a number this artifact does not hold.
    cond: Dict[str, float] = {}
    if mins is not None:
        cond[pi.LGBM_NAMES["minutes"]] = mins
    for st in bf.STATS:
        if values[st] is not None:
            cond[pi.LGBM_NAMES[st]] = values[st]
    ivs = pi.conditional_intervals(calibration, cond)

    minutes_cell = bf.stat_cell(mins, None if mins is not None else minutes_reason,
                                bf.interval_cell(ivs.get("minutes")))
    stats = {st: bf.stat_cell(values[st], None if values[st] is not None else why,
                              bf.interval_cell(ivs.get(st))) for st in bf.STATS}

    b8: Dict[str, Any] = {}
    if cond_ok:
        try:
            b8["minutes"] = round(float(prr.conditional_8b("minutes", [item])[0]), 2)
            if stats_ok:
                for st in bf.STATS:
                    b8[st] = round(float(prr.conditional_8b(st, [item])[0]), 2)
        except ValueError:
            b8 = {}
    return {**base, "participation": participation, "minutes": minutes_cell, "stats": stats,
            "baseline_8b": b8, "reasons": reasons}


def main(argv: Optional[Sequence[str]] = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--warehouse", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--now", help="ISO UTC override for deterministic runs (never backdated past tip-off "
                                 "to fake a pregame label: the label is derived, not asserted)")
    args = a.parse_args(argv)
    now = pi.snaps.parse_time(args.now) if args.now else datetime.now(timezone.utc)
    try:
        doc = forecast(args.warehouse.expanduser(), now=now)
    except bf.GateRefused as exc:
        print(json.dumps({"status": "gate_refused", "reason": str(exc)}), file=sys.stderr)
        return 3
    bf.write_once(args.out.expanduser(), doc)
    print(json.dumps({"out": str(args.out), "forecast_sha256": doc["forecast_sha256"],
                      **doc["counts"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
