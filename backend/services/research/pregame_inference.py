"""Step 8D.3C: frozen-model pregame inference from pregame snapshots. RESEARCH_ONLY, never published.

Features are built by the SAME code that built every training/validation
feature (`player_features._sample`, `opponent_features.features`); the only
difference is that the target game has no warehouse row yet, so a minimal
pregame observation (game id, team, opponent, season type, scheduled start)
stands in for it. Nothing of the target game's result is ever read.

Gates, in order, each producing explicit abstentions instead of silent output:
  1. snapshot integrity and pregame timing (snapshot and inference before tip-off)
  2. frozen model files == the hashes frozen in the Step 8D protocol; model
     input names == the frozen feature schemas
  3. historical-data freshness: every completed team game (start + 4 h <= cutoff)
     must be in the warehouse with its player rows; otherwise the affected
     predictions abstain (stale or missing history)
  4. historical eligibility rules (Step 8B/8C): participation needs a defect-free
     L10 window and an earlier listing; conditional predictions need a full valid L10
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import opponent_features as of
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import player_participation_lgbm as pp
from backend.services.research import player_pipeline_readiness as pr
from backend.services.research import player_stats_lgbm as ps_
from backend.services.research import pregame_snapshots as snaps

VERSION = "pregame-inference-8d3c.6"
RECORD_SCHEMA = "pregame-prediction-5"          # v4 + sealed, verified warehouse release provenance (B4.3)
#: v5 + a versioned `threshold_probabilities` block (WP-F.3B). Written only when threshold
#: probabilities are attached; a record without them stays v5 and scores exactly as before,
#: so `prospective-protocol-1` is unaffected. Everything v5 carries, v6 carries unchanged.
THRESHOLD_RECORD_SCHEMA = "pregame-prediction-6"
RELEASE_SEALED_SCHEMAS = (RECORD_SCHEMA, THRESHOLD_RECORD_SCHEMA)
#: Written when no verified warehouse release is supplied (B1–B3 path, offline dry runs). Never prospective-eligible.
UNRELEASED_SCHEMA = "pregame-prediction-4"
LEGACY_SCHEMAS = ("pregame-prediction-1", "pregame-prediction-2", "pregame-prediction-3",
                  "pregame-prediction-4")       # still verify; never rewritten
CREATION_STAMPED = ("pregame-prediction-2", "pregame-prediction-3", "pregame-prediction-4",
                    "pregame-prediction-5", "pregame-prediction-6")
WAREHOUSE_PROVENANCE_SCHEMA = "pregame-warehouse-provenance-1"
INTERVAL_METHOD = "frozen_val_early_abs_conformal"
INTERVAL_LEVELS = ("0.5", "0.8", "0.9")
INTERVAL_STATS = ("minutes", "pts", "reb", "ast")
INTERVAL_CALIBRATION_VERSION = "step8d2-8d54345b"
INTERVAL_POSTPROCESSING = ("8D.2 evaluate(): lower = max(point - q, 0); upper = max(max(point + q, 0), lower). "
                           "No other adjustment.")
INTERVAL_NOTE = ("Conditional on playing: frozen LightGBM conditional point (minutes = 8C.1 L1 median; PTS/REB/AST = "
                 "8C.2) +/- the frozen 8D.2 split-conformal |residual| quantile fitted on val_early. Not multiplied by "
                 "P(play). No unconditional (availability-mixed) interval was validated, so none is recorded.")
UNCONDITIONAL_INTERVALS = {"status": "unavailable",
                           "reason": "no unconditional (P(play)-mixed) predictive distribution was fitted or validated in 8D.2"}
BASELINE_NOTE = ("Step 8B frozen baselines (selection.json, chosen on validation; no refit): P(play) = train-split "
                 "logistic; minutes = mean of the last 5 appearances; PTS = mean of the last 10; REB/AST = "
                 "(L10 stat mean / L10 minutes mean) x the L5 minutes mean. The conditional values are window "
                 "means, so P(play) x value is an availability-adjusted mean-based estimate. The LightGBM minutes "
                 "value is a conditional MEDIAN and is not comparable as a mean.")
BASELINE_NAMES = {"minutes": "minutes_l5_mean", "pts": "pts_l10_mean",
                  "reb": "reb_rate_l10_x_minutes_l5", "ast": "ast_rate_l10_x_minutes_l5"}
LGBM_NAMES = {"minutes": "minutes_conditional_median_l1", "pts": "pts_conditional",
              "reb": "reb_conditional", "ast": "ast_conditional"}
LABEL = "RESEARCH_ONLY"
FRANCHISE_SEASON_TYPES = (2, 3, 5)
MINUTES_NOTE = ("8C.1 minutes is an L1 model: a conditional MEDIAN given that he plays, not a conditional mean. "
                "P(play) x median is an availability-adjusted median-based estimate, not an expected value.")


def iso_us(t: datetime) -> str:
    """Microsecond UTC stamp for the record's own clock readings (snapshot source stamps are whole seconds)."""
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class InferenceRefused(Exception):
    pass


class DuplicateRecord(FileExistsError):
    """This snapshot already has a prediction record (distinct from any other file-system error)."""


# --------------------------------------------------------------------------- frozen models


def verify_frozen(models: pr.Models, protocol: Dict[str, Any], schemas: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Model file hashes must equal the protocol's; model input names must equal the frozen schemas."""
    frozen = protocol["frozen_inputs"]["model_files_sha256"]
    loaded = {k: v for k, v in models.hashes.items()}
    hash_ok = all(loaded.get(k) == v for k, v in frozen.items())
    s8b = schemas.get("8b") or {}
    names = {
        "8b/logistic": tuple(models.logistic.inputs) == tuple(s8b.get("logistic_inputs") or ()) == pb.LOGISTIC_INPUTS,
        "8c3": tuple(models.participation.booster.feature_name()) == tuple(schemas["8c3"]["inputs"]) == pp.FEATURES,
        "8c1": tuple(models.minutes.booster.feature_name()) == tuple(schemas["8c1"]["inputs"]) == pm.FEATURES,
        **{f"8c2/{s}": tuple(models.stats[s].names) == ps_.inputs(s, "full") for s in ps_.TARGETS},
    }
    lag_ok = all(schemas[k]["postgame_lag_hours"] == pf.POSTGAME_LAG.total_seconds() / 3600 for k in schemas)
    out = {"model_hashes_match_protocol": hash_ok, "input_names_match_schema": names,
           "postgame_lag_matches": lag_ok, "hashes": {k: loaded.get(k) for k in sorted(frozen)},
           "baseline_8b_selection": dict(pr.BASELINE_8B)}
    out["ok"] = hash_ok and all(names.values()) and lag_ok
    if not out["ok"]:
        raise InferenceRefused(f"frozen model verification failed: {out}")
    return out


# --------------------------------------------------------------------------- intervals


def verify_intervals(intervals_doc_bytes: bytes, prospective: Dict[str, Any], prospective_sha256_file: str,
                     artifact_hashes: Dict[str, Any]) -> Dict[str, Any]:
    """The frozen 8D.2 offsets, verified three ways before any record may carry them.

    intervals.json SHA-256 == the prospective protocol's interval_source_sha256 == 8D.2 artifact_hashes.json;
    the protocol's own hash == its PROTOCOL_SHA256 file; the protocol's offsets == the source's offsets
    for the frozen method; each offset pair is symmetric, finite and widens with the level (nested).
    Any failure raises InferenceRefused: nothing is regenerated.
    """
    from backend.services.research import prospective_protocol as pp_
    digest = hashlib.sha256(intervals_doc_bytes).hexdigest()
    fi = prospective.get("frozen_inputs") or {}
    proto_sha = pp_.protocol_sha256(prospective)
    errs = []
    if proto_sha != prospective_sha256_file.strip():
        errs.append("prospective_protocol_hash_mismatch")
    if fi.get("interval_method") != INTERVAL_METHOD or pp_.INTERVAL_METHOD != INTERVAL_METHOD:
        errs.append("interval_method_mismatch")
    if digest != fi.get("interval_source_sha256"):
        errs.append("intervals_json_hash_mismatch_protocol")
    if digest != (artifact_hashes.get("sha256") or {}).get("intervals.json"):
        errs.append("intervals_json_hash_mismatch_8d2_artifact_hashes")
    try:
        src = json.loads(intervals_doc_bytes)["stats"]
    except Exception:
        src, errs = {}, errs + ["intervals_json_unreadable"]
    offsets: Dict[str, Dict[str, List[float]]] = {}
    for st in INTERVAL_STATS:
        prev = 0.0
        for lvl in INTERVAL_LEVELS:
            try:
                a = list(src[st]["methods"][INTERVAL_METHOD][lvl]["offsets"])
                b = list(fi["interval_offsets"][st][lvl])
            except (KeyError, TypeError):
                errs.append(f"offsets_missing:{st}:{lvl}")
                continue
            if a != b:
                errs.append(f"offsets_differ_from_protocol:{st}:{lvl}")
            if not (len(a) == 2 and all(np.isfinite(a)) and a[0] == -a[1] and a[1] > prev):
                errs.append(f"offsets_not_symmetric_nested:{st}:{lvl}")
            else:
                prev = a[1]
            offsets.setdefault(st, {})[lvl] = a
    if errs:
        raise InferenceRefused(f"interval calibration verification failed: {errs}")
    return {"method": INTERVAL_METHOD, "calibration_version": INTERVAL_CALIBRATION_VERSION,
            "artifact": "player_uncertainty/step8d2-8d54345b/intervals.json", "artifact_sha256": digest,
            "prospective_protocol_sha256": proto_sha, "postprocessing": INTERVAL_POSTPROCESSING,
            "offsets": offsets}


def conditional_intervals(cal: Optional[Dict[str, Any]], cond: Dict[str, float]) -> Dict[str, Any]:
    """Per stat: 50/80/90% conditional-on-playing intervals, or an explicit abstention. No fabricated bounds."""
    out: Dict[str, Any] = {}
    for st in INTERVAL_STATS:
        point = cond.get(LGBM_NAMES[st])
        if cal is None:
            out[st] = {"status": "abstained", "abstention_reason": "interval_calibration_unavailable"}
            continue
        if point is None or not np.isfinite(point):
            out[st] = {"status": "abstained", "abstention_reason": "no_conditional_prediction"}
            continue
        offs = (cal.get("offsets") or {}).get(st) or {}
        if any(lvl not in offs for lvl in INTERVAL_LEVELS):
            out[st] = {"status": "abstained", "abstention_reason": "interval_calibration_missing_for_stat"}
            continue
        levels = {}
        for lvl in INTERVAL_LEVELS:
            a, b = offs[lvl]
            lo = max(point + a, 0.0)
            hi = max(max(point + b, 0.0), lo)
            levels[lvl] = {"nominal_coverage": float(lvl), "lower": lo, "upper": hi,
                           "offsets": [a, b], "lower_clipped_at_zero": point + a < 0}
        out[st] = {"status": "predicted", "point": point, "point_name": LGBM_NAMES[st],
                   "method": cal["method"], "calibration_version": cal["calibration_version"],
                   "artifact_sha256": cal["artifact_sha256"], "levels": levels}
        if not intervals_valid(out[st]):
            raise InferenceRefused(f"interval invariants failed for {st}")
    return out


def intervals_valid(iv: Dict[str, Any]) -> bool:
    """0 <= lower <= upper, all finite, and 50% inside 80% inside 90%."""
    ls = [iv["levels"][l] for l in INTERVAL_LEVELS]
    if not all(np.isfinite(x["lower"]) and np.isfinite(x["upper"]) and 0 <= x["lower"] <= x["upper"] for x in ls):
        return False
    return all(o["lower"] <= i["lower"] and i["upper"] <= o["upper"] for i, o in zip(ls, ls[1:]))


# --------------------------------------------------------------------------- history


@dataclass(frozen=True)
class PregameObservation:
    """The target game as known before tip-off. Carries no statistic of the target game."""
    game_id: str
    athlete_id: str
    team_id: int
    opponent_team_id: int
    season_type: int
    date_utc: str


@dataclass
class History:
    """Read-only warehouse view: athlete rows, unstored-appearance gaps, team games, fixtures."""
    by_athlete: Dict[str, List[Any]]              # athlete -> franchise RowVerdicts sorted by start
    gaps: Dict[str, List[Tuple[str, str]]]
    home_team: Dict[str, int]
    team_games: Dict[int, List[of.TeamGame]]
    fixtures: Dict[str, of.Fixture]
    games_with_player_rows: Dict[str, set]        # game_id -> warehouse team ids with stored player rows
    warehouse_game_ids: set
    #: Snapshots and ESPN schedules use ESPN team ids; the warehouse has its own team_id (teams.espn_id maps them).
    espn_to_wh: Dict[str, int]

    def wh(self, espn_team: str) -> Optional[int]:
        return self.espn_to_wh.get(str(espn_team))

    def espn(self, wh_team: int) -> Optional[str]:
        return next((e for e, w in self.espn_to_wh.items() if w == wh_team), None)


def build_history(verdicts: Sequence[Any], unknown, home_team, opponent, player_team_rows,
                  espn_to_wh: Dict[str, int]) -> History:
    by: Dict[str, List[Any]] = {}
    for v in verdicts:
        if v.observation.franchise_game:
            by.setdefault(v.observation.athlete_id, []).append(v)
    for rows in by.values():
        rows.sort(key=lambda v: (pf.parse_time(v.observation.date_utc), v.observation.game_id))
    games, fixtures = opponent
    if len(set(espn_to_wh.values())) != len(espn_to_wh):
        raise InferenceRefused("ESPN -> warehouse team map is not one-to-one")
    return History(by, unknown, home_team, games, fixtures, player_team_rows, set(fixtures), dict(espn_to_wh))


# --------------------------------------------------------------------------- freshness gate


def schedule_games(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for ev in (payload or {}).get("events") or []:
        comp = (ev.get("competitions") or [{}])[0]
        status = ((comp.get("status") or ev.get("status") or {}).get("type") or {})
        st = ev.get("seasonType") or {}
        out.append({"game_id": str(ev.get("id")), "start": snaps.parse_time(comp.get("date") or ev["date"]),
                    "state": status.get("state"), "status_name": status.get("name") or "",
                    "season_type": int(st.get("type") or st.get("id") or 0),
                    "teams": sorted(str((c.get("team") or {}).get("id")) for c in comp.get("competitors") or [])})
    return out


def team_freshness(team: str, schedule: Optional[List[Dict[str, Any]]], history: History,
                   cutoff: datetime, since: Optional[datetime] = None) -> Dict[str, Any]:
    """usable | stale | missing | unknown for one team's completed games before cutoff - lag."""
    if schedule is None:
        return {"team_id": team, "status": "unknown", "reason": "team schedule unavailable"}
    wh_team = history.wh(team)
    if wh_team is None:
        return {"team_id": team, "status": "unknown", "reason": "ESPN team id not in the warehouse team map"}
    usable_until = cutoff - pf.POSTGAME_LAG
    missing, stale, unsettled = [], [], []
    for g in schedule:
        if g["start"] > usable_until or (since is not None and g["start"] < since):
            continue
        if g["season_type"] not in FRANCHISE_SEASON_TYPES:
            continue
        if any(x in g["status_name"].upper() for x in ("POSTPONED", "CANCELED", "CANCELLED")):
            continue
        if g["state"] != "post":
            unsettled.append(g["game_id"])
        elif g["game_id"] not in history.warehouse_game_ids:
            missing.append(g["game_id"])
        elif wh_team not in history.games_with_player_rows.get(g["game_id"], set()):
            stale.append(g["game_id"])
    status = "missing" if missing else "stale" if stale or unsettled else "usable"
    return {"team_id": team, "warehouse_team_id": wh_team, "status": status, "missing_games": missing, "stale_games": stale,
            "unsettled_games": unsettled, "usable_until": snaps.iso(usable_until)}


# --------------------------------------------------------------------------- features


def assemble(athlete: str, team: int, opponent: int, game_id: str, home_team_id: int, away_team_id: int,
             tipoff: datetime, season_type: int, history: History, cutoff: Optional[datetime] = None) -> pb.Item:
    """Approved L3/L5/L10 + context features for a pregame candidate, via the training feature code."""
    cutoff = tipoff if cutoff is None else cutoff
    if cutoff > tipoff:
        raise pf.LeakageError("cutoff after tip-off")
    usable_until = cutoff - pf.POSTGAME_LAG
    rows = history.by_athlete.get(athlete, [])
    prior = [v for v in rows if pf.parse_time(v.observation.date_utc) <= usable_until
             and v.observation.game_id != game_id]
    gaps = sorted(pf.parse_time(d) for d, g in history.gaps.get(athlete, ()) if g != game_id)
    o = PregameObservation(game_id, athlete, team, opponent, season_type, snaps.iso(tipoff))
    sample = pf._sample(o, athlete, tipoff, cutoff, prior, gaps, usable_until, {**history.home_team, game_id: home_team_id})
    fixtures = {**history.fixtures, game_id: of.Fixture(home_team_id, away_team_id)}
    sample.features_opponent = of.features(sample, team, opponent, history.team_games, fixtures)  # type: ignore[attr-defined]
    return pb.Item(sample, None)  # type: ignore[arg-type]


def prior_teams(athlete: str, history: History, team: int, usable_until: datetime) -> Dict[int, datetime]:
    """Other teams in his last 10 listed games, with the time of his last listing for each."""
    rows = [v for v in history.by_athlete.get(athlete, []) if pf.parse_time(v.observation.date_utc) <= usable_until][-10:]
    out: Dict[int, datetime] = {}
    for v in rows:
        if v.observation.team_id != team:
            out[v.observation.team_id] = pf.parse_time(v.observation.date_utc)
    return out


def input_hash(values: Dict[str, Any]) -> str:
    clean = {k: (None if v is None or (isinstance(v, float) and np.isnan(v)) else round(float(v), 9)) for k, v in values.items()}
    return hashlib.sha256(snaps.canonical(clean).encode()).hexdigest()


# --------------------------------------------------------------------------- inference


def predict_game(snapshot: Dict[str, Any], models: pr.Models, history: History,
                 schedules: Dict[str, Optional[List[Dict[str, Any]]]], inferred_at: datetime,
                 frozen: Dict[str, Any], runtime: Dict[str, Any], *, replay: bool = False,
                 provenance: Optional[Dict[str, Any]] = None,
                 clock: Optional[Callable[[], datetime]] = None,
                 extra_source_times: Optional[Dict[str, Optional[str]]] = None,
                 warehouse_release: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """`replay=True` (offline re-run) may execute after tip-off; such a record is never labelled pregame.

    `inferred_at` is when inference started. `clock` (default: the UTC wall clock) is read once when
    inference completes and once when the record is created; creation must be strictly later than
    every source retrieval, the feature cutoff and inference completion, and (pregame) before tip-off.

    `warehouse_release` (from `warehouse_provenance`) makes the record `pregame-prediction-5`: its
    sealed base-release reference, publication evidence and top-up chain are checked here, and the
    release's availability time joins the strict timing rule. Without it the record is
    `pregame-prediction-4`, exactly as in B1–B3, and is never prospective-eligible.
    """
    clock = clock or (lambda: datetime.now(timezone.utc))
    if not snaps.verify(snapshot):
        raise InferenceRefused("snapshot hash does not verify")
    g = snapshot["game"]
    tipoff = snaps.parse_time(g["scheduled_tipoff_utc"])
    if snaps.parse_time(snapshot["captured_at_utc"]) >= tipoff:
        raise InferenceRefused("snapshot is not before tip-off")
    if inferred_at >= tipoff and not replay:
        raise InferenceRefused("inference is not before tip-off")
    gid, home, away = g["game_id"], g["home_team_id"], g["away_team_id"]
    cutoff = tipoff                                     # the original Step 8B/8C prediction cutoff
    usable_until = cutoff - pf.POSTGAME_LAG
    sched = schedules.get(home) or schedules.get(away) or []
    entry = next((x for x in sched if x["game_id"] == gid), None)
    season_type = entry["season_type"] if entry else None
    fresh = {t: team_freshness(t, schedules.get(t), history, cutoff) for t in (home, away)}
    if warehouse_release is not None:
        errs = warehouse_release_errors(warehouse_release, runtime, cutoff, usable_until)
        if errs:                                    # provenance is never a replay-tolerated defect
            raise InferenceRefused("warehouse_release: " + ", ".join(errs))
        scope = exception_scope(warehouse_release["base"]["unreconciled_games"], history)
        if scope["unscoped"]:                       # impact cannot be established: refuse the game
            raise InferenceRefused("warehouse_release: " + ", ".join(
                f"unreconciled_game_not_scoped:{g}" for g in scope["unscoped"]))

    players = []
    for p in snapshot["players"]:
        team = p["team_id"]
        opp = away if team == home else home
        reasons: List[str] = []
        w_team, w_opp, w_home, w_away = (history.wh(x) for x in (team, opp, home, away))
        out: Dict[str, Any] = {"athlete_id": p["athlete_id"], "team_id": team,
                               "source_status": {"espn_injury_status": p["injury_status"], "match": p["injury_match"],
                                                 "espn_date": p["injury_espn_date"],
                                                 "note": "ESPN report, not the official NBA inactive list; not a DNP label"}}
        if None in (w_team, w_opp, w_home, w_away):
            reasons.append("team_identity_unmapped")
        if p["team_membership"] != "verified_pregame_roster":
            reasons.append(f"team_membership_{p['team_membership']}")
        if season_type not in FRANCHISE_SEASON_TYPES:
            reasons.append("season_type_unknown_or_not_franchise")
        if fresh[team]["status"] != "usable":
            reasons.append(f"own_team_history_{fresh[team]['status']}")
        for t, last in sorted(prior_teams(p["athlete_id"], history, w_team, usable_until).items() if w_team else []):
            # a traded player's earlier team: its games up to his last listing there must be complete
            et = history.espn(t)
            f = team_freshness(et, schedules.get(et), history, min(cutoff, last + pf.POSTGAME_LAG)) if et else \
                {"status": "unknown"}
            if f["status"] != "usable":
                reasons.append(f"previous_team_espn_{et}_history_{f['status']}")
        if reasons:
            out.update(status="abstained", abstention_reasons=reasons,
                       subgroup_labels={"schema": SUBGROUP_LABEL_SCHEMA, "status": "not_assembled"},
                       baseline_8b={"status": "abstained", "abstention_reasons": list(reasons), "predictions": {}},
                       paired_eligible={k: False for k in PAIRED_ENDPOINTS},
                       intervals_conditional=conditional_intervals(frozen.get("intervals"), {}),
                       intervals_unconditional=dict(UNCONDITIONAL_INTERVALS))
            players.append(out)
            continue
        item = assemble(p["athlete_id"], w_team, w_opp, gid, w_home, w_away, tipoff, season_type, history, cutoff)
        s = item.sample
        out["subgroup_labels"] = subgroup_labels(s)       # analysis-only; the SAME sample both pipelines use
        part_ok = not (set(s.window_reasons[10]) & pb.WINDOW_DEFECTS) and (s.features["listed_last_10"] or 0) >= 1
        cond_ok = s.window_ok(10)
        opp_feats = s.features_opponent  # type: ignore[attr-defined]
        stats_ok = cond_ok and fresh[opp]["status"] == "usable"
        values: Dict[str, Any] = {}
        pred: Dict[str, Any] = {}
        if part_ok:
            pred["participation_probability"] = float(pr.participation_lgbm(models, [item])[0])
            values.update({k: s.features[k] for k in pp.FEATURES})
        else:
            reasons.append("participation_ineligible:" + "+".join(sorted(set(s.window_reasons[10])) or ["no_earlier_listing"]))
        cond: Dict[str, Any] = {}
        if cond_ok:
            mins = float(models.minutes.predict([item])[0])
            cond["minutes_conditional_median_l1"] = mins
            values.update({k: s.features[k] for k in pm.FEATURES})
            if stats_ok:
                extra = {item.key: {"pred_minutes_lgbm": mins,
                                    "pred_minutes_blend": float(ps_.apply_blend(models.blend_weights, [item])[0]),
                                    **opp_feats}}
                for st in ps_.TARGETS:
                    cond[f"{st}_conditional"] = float(models.stats[st].predict([item], extra)[0])
                values.update({f"extra:{k}": v for k, v in extra[item.key].items()})
            else:
                reasons.append(f"stats_abstained:opponent_history_{fresh[opp]['status']}")
        else:
            reasons.append("conditional_ineligible:" + "+".join(sorted(s.window_reasons[10])))
        pred["conditional_on_playing"] = cond
        if "participation_probability" in pred and cond:
            pp_ = pred["participation_probability"]
            names = {"minutes_conditional_median_l1": "minutes_median_x_p_play", "pts_conditional": "pts_x_p_play",
                     "reb_conditional": "reb_x_p_play", "ast_conditional": "ast_x_p_play"}
            pred["availability_adjusted"] = {names[k]: pp_ * v for k, v in cond.items()}
        flags = []
        if p["injury_status"] == "Out" and pred.get("participation_probability", 0) > 0.5:
            flags.append("espn_out_but_model_p_play_above_0.5")
        if p["injury_match"] == "report_unavailable":
            flags.append("injury_report_unavailable")
        out.update(status="predicted" if cond or "participation_probability" in pred else "abstained",
                   predictions=pred, abstention_reasons=reasons, flags=flags,
                   feature_window_reasons={str(n): s.window_reasons[n] for n in pf.WINDOWS},
                   input_values_sha256=input_hash(values) if values else None,
                   opponent_features_available=all(v is not None for v in opp_feats.values()))
        out["baseline_8b"] = baseline_8b(models, item, part_ok, stats_ok, cond_ok)
        out["intervals_conditional"] = conditional_intervals(frozen.get("intervals"), cond)
        out["intervals_unconditional"] = dict(UNCONDITIONAL_INTERVALS)
        out["paired_eligible"] = paired_eligible(out)
        players.append(out)

    completed_at = clock()
    created_at = clock()
    if created_at <= completed_at:              # a coarse wall clock: re-read once before failing closed
        created_at = clock()
    sources = source_times(snapshot)
    sources.update({f"extra:{k}": v for k, v in sorted((extra_source_times or {}).items())})
    timing = {"snapshot_captured_at_utc": snapshot["captured_at_utc"],
              "source_retrieved_at": sources,
              "feature_cutoff_utc": snaps.iso(usable_until),
              "warehouse_latest_fetched_at": runtime.get("warehouse_latest_fetched_at"),
              "inference_started_at_utc": iso_us(inferred_at),
              "inference_completed_at_utc": iso_us(completed_at)}
    if warehouse_release is not None:
        b = warehouse_release["base"]
        timing["warehouse_release"] = {"generated_at_utc": b["generated_at_utc"],
                                       "available_at_utc": (b.get("publication") or {}).get("available_at_utc")}
    violations = timing_violations(timing, iso_us(created_at), tipoff)
    if not replay and violations:
        raise InferenceRefused("timing: " + ", ".join(violations))
    rec = {
        "schema_version": RECORD_SCHEMA if warehouse_release is not None else UNRELEASED_SCHEMA,
        "label": LABEL, "inference_version": VERSION,
        "snapshot": {"sha256": snapshot["snapshot_sha256"], "window": snapshot["window"],
                     "captured_at_utc": snapshot["captured_at_utc"], "schema_version": snapshot["schema_version"]},
        "game": {**g, "season_type": season_type},
        "prediction_cutoff_utc": snaps.iso(cutoff), "history_usable_until_utc": snaps.iso(usable_until),
        "inferred_at_utc": snaps.iso(inferred_at),
        "provenance": {"mode": "offline_replay" if replay else "pregame", **(provenance or {}),
                       "authentic_pregame": (not replay) and (provenance or {}).get("all_sources_before_tipoff", True)
                       and inferred_at < tipoff and created_at < tipoff and not violations},
        "timing": timing, "timing_violations": violations,
        "record_created_at_utc": iso_us(created_at),
        "minutes_before_tipoff": round((tipoff - inferred_at).total_seconds() / 60, 2),
        "freshness": fresh, "frozen_models": frozen, "runtime": runtime,
        "feature_schema": {"source_schema": "player-features-1", "participation": list(pp.FEATURES),
                           "minutes": list(pm.FEATURES), "stats": {s: list(ps_.inputs(s, "full")) for s in ps_.TARGETS}},
        "notes": {"minutes": MINUTES_NOTE, "baseline_8b": BASELINE_NOTE,
                  "intervals": INTERVAL_NOTE,
                  "paired": "paired_eligible[endpoint] is true only when BOTH pipelines produced a valid value",
                  "availability": "participation_probability is model-estimated from box-score history only; "
                                  "ESPN status is carried alongside and does not alter any model value"},
        "counts": {"candidates": len(players), "predicted": sum(p["status"] == "predicted" for p in players),
                   "abstained": sum(p["status"] == "abstained" for p in players),
                   "baseline_8b_predicted": sum(p["baseline_8b"]["status"] == "predicted" for p in players),
                   "paired_eligible": {k: sum(p["paired_eligible"][k] for p in players) for k in PAIRED_ENDPOINTS},
                   "intervals_predicted": {st: sum(p["intervals_conditional"][st]["status"] == "predicted"
                                                   for p in players) for st in INTERVAL_STATS}},
        "interval_calibration": ({k: v for k, v in frozen["intervals"].items() if k != "offsets"}
                                 if frozen.get("intervals") else {"status": "unavailable"}),
        "players": players,
    }
    if warehouse_release is not None:
        rec["warehouse_release"] = warehouse_release
    rec["record_sha256"] = snaps.content_sha256({k: v for k, v in rec.items()})
    return rec


PAIRED_ENDPOINTS = ("participation", "minutes", "pts", "reb", "ast")


def baseline_8b(models: pr.Models, item: pb.Item, part_ok: bool, stats_ok: bool, cond_ok: bool) -> Dict[str, Any]:
    """Frozen Step 8B predictions from the SAME assembled pregame item, cutoff and gates as LightGBM.

    Participation uses 8B's own eligibility (identical to the LightGBM participation gate); the
    conditional baselines need a valid L10 window (8B's value eligibility); PTS/REB/AST also take
    the same opponent-history freshness gate as LightGBM so the two are scored on one population.
    """
    reasons: List[str] = []
    pred: Dict[str, Any] = {}
    values: Dict[str, Any] = {}
    if part_ok:
        row = pb.logistic_row(item, pb.Config().frequency_alpha)
        pred["participation_probability"] = float(models.logistic.predict([row])[0])
        values.update({f"logistic:{k}": v for k, v in zip(pb.LOGISTIC_INPUTS, row)})
    else:
        reasons.append("participation_ineligible:" + "+".join(sorted(set(item.sample.window_reasons[10])) or ["no_earlier_listing"]))
    cond: Dict[str, float] = {}
    if cond_ok:
        targets = ("minutes", "pts", "reb", "ast") if stats_ok else ("minutes",)
        for st in targets:
            try:
                cond[BASELINE_NAMES[st]] = float(pr.conditional_8b(st, [item])[0])
            except ValueError as exc:            # a window mean missing on a window flagged valid
                reasons.append(f"8b_{st}_feature_missing:{exc}")
        for n in (5, 10):
            for st in ("minutes", "pts", "reb", "ast"):
                values[f"{st}_l{n}_mean"] = item.sample.features.get(f"{st}_l{n}_mean")
        if not stats_ok:
            reasons.append("stats_abstained:same_gate_as_lightgbm")
    else:
        reasons.append("conditional_ineligible:" + "+".join(sorted(item.sample.window_reasons[10])))
    pred["conditional_on_playing"] = cond
    if "participation_probability" in pred and cond:
        p = pred["participation_probability"]
        pred["availability_adjusted"] = {f"{k}_x_p_play": p * v for k, v in cond.items()}
    return {"status": "predicted" if cond or "participation_probability" in pred else "abstained",
            "selection": dict(pr.BASELINE_8B), "predictions": pred, "abstention_reasons": reasons,
            "input_values_sha256": input_hash(values) if values else None}


def paired_eligible(player: Dict[str, Any]) -> Dict[str, bool]:
    lg, b8 = player.get("predictions") or {}, (player.get("baseline_8b") or {}).get("predictions") or {}
    lc, bc = lg.get("conditional_on_playing") or {}, b8.get("conditional_on_playing") or {}
    out = {"participation": "participation_probability" in lg and "participation_probability" in b8}
    for st in ("minutes", "pts", "reb", "ast"):
        out[st] = LGBM_NAMES[st] in lc and BASELINE_NAMES[st] in bc
    return out


def source_times(snapshot: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """Every `retrieved_at` in the snapshot's source provenance, keyed by its path (None = not retrieved)."""
    out: Dict[str, Optional[str]] = {}

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if "retrieved_at" in node:
                out[path] = node["retrieved_at"]
            for k, v in sorted(node.items()):
                if isinstance(v, dict):
                    walk(v, f"{path}.{k}" if path else k)
    walk(snapshot.get("sources") or {}, "")
    return out


def timing_violations(timing: Dict[str, Any], created_at: Optional[str], tipoff: datetime) -> List[str]:
    """Strict clock order: every input < record creation; inference start <= completion < creation < tip-off.
    A missing required timestamp is a violation. A source with retrieved_at None was not read, so it
    supplied nothing and is not checked."""
    if not created_at:
        return ["record_created_at_missing"]
    created = snaps.parse_time(created_at)
    v: List[str] = []
    if not created < tipoff:
        v.append("record_created_not_before_tipoff")
    required = ("snapshot_captured_at_utc", "feature_cutoff_utc", "inference_started_at_utc", "inference_completed_at_utc")
    stamps = {k: timing.get(k) for k in required}
    stamps.update({f"source:{k}": t for k, t in (timing.get("source_retrieved_at") or {}).items() if t is not None})
    wr_t = timing.get("warehouse_release")
    if wr_t is not None:                          # v5: the release must be readable before the record exists
        stamps["warehouse_release.generated_at_utc"] = wr_t.get("generated_at_utc")
        stamps["warehouse_release.available_at_utc"] = wr_t.get("available_at_utc")
    if timing.get("warehouse_latest_fetched_at") is not None:
        stamps["warehouse_latest_fetched_at"] = timing["warehouse_latest_fetched_at"]
    for k, t in stamps.items():
        if t is None:
            v.append(f"{k}:missing")
        elif not snaps.parse_time(t) < created:
            v.append(f"{k}:not_before_record_creation")
    s, c = timing.get("inference_started_at_utc"), timing.get("inference_completed_at_utc")
    if s and c and snaps.parse_time(c) < snaps.parse_time(s):
        v.append("inference_completed_before_started")
    return v


def verify_record(rec: Dict[str, Any]) -> bool:
    schema = rec.get("schema_version")
    if schema in CREATION_STAMPED and not rec.get("record_created_at_utc"):
        return False
    if schema in RELEASE_SEALED_SCHEMAS and not _provenance_sealed(rec.get("warehouse_release")):
        return False
    if schema in LEGACY_SCHEMAS and "warehouse_release" in rec:
        return False
    if schema == THRESHOLD_RECORD_SCHEMA and not rec.get("threshold_probabilities"):
        return False      # the only thing v6 adds; a v6 record without it is malformed
    if schema != THRESHOLD_RECORD_SCHEMA and "threshold_probabilities" in rec:
        return False      # and no earlier schema may smuggle one in
    return schema in (THRESHOLD_RECORD_SCHEMA, RECORD_SCHEMA, *LEGACY_SCHEMAS) and \
        rec.get("record_sha256") == snaps.hashlib.sha256(
        snaps.canonical({k: v for k, v in rec.items() if k != "record_sha256"}).encode()).hexdigest()


# --------------------------------------------------------------------------- warehouse provenance (v5)


def warehouse_provenance(base_reference: Dict[str, Any], topup_record: Dict[str, Any], final_sqlite_sha256: str,
                         window_pin: Dict[str, Any]) -> Dict[str, Any]:
    """The sealed `warehouse_release` block of a v5 record (checked again by predict_game)."""
    tr = topup_record
    block = {
        "schema_version": WAREHOUSE_PROVENANCE_SCHEMA,
        "base": dict(base_reference),
        "window_pin": dict(window_pin),
        "topup": {"record_sha256": tr.get("record_sha256"), "version": tr.get("version"),
                  "base_sqlite_sha256": tr.get("base_warehouse_sha256"),
                  "final_sqlite_sha256": tr.get("temp_warehouse_sha256"),
                  "feature_cutoff_utc": tr.get("feature_cutoff_utc"),
                  "history_usable_until_utc": tr.get("history_usable_until_utc"),
                  "added_games": [a.get("game_id") for a in tr.get("added_games") or []],
                  "quarantined": list(tr.get("quarantined") or []),
                  "unsettled_games": list(tr.get("unsettled_games") or []),
                  "plan_states": {g: (p or {}).get("state") for g, p in sorted((tr.get("plan") or {}).items())},
                  "sources": tr.get("sources") or {},
                  "record_verifies": _topup_record_verifies(tr)},
        "final_sqlite_sha256": final_sqlite_sha256,
    }
    block["provenance_sha256"] = snaps.content_sha256({k: v for k, v in block.items() if k != "provenance_sha256"})
    return block


def _topup_record_verifies(tr: Dict[str, Any]) -> bool:
    from backend.services.research import warehouse_topup as wt
    return bool(tr.get("record_sha256")) and tr["record_sha256"] == wt.payload_sha(
        {k: v for k, v in tr.items() if k != "record_sha256"})


def _provenance_sealed(block: Any) -> bool:
    return (isinstance(block, dict) and block.get("schema_version") == WAREHOUSE_PROVENANCE_SCHEMA
            and block.get("provenance_sha256") == snaps.content_sha256(
                {k: v for k, v in block.items() if k != "provenance_sha256"}))


SUBGROUP_LABEL_SCHEMA = "pregame-subgroup-labels-1"
INDETERMINATE = "indeterminate"


def subgroup_labels(sample: Any) -> Dict[str, Any]:
    """Protocol-1 subgroup labels from the pregame feature sample (analysis-only metadata, sealed in the record).

    Definitions are protocol v2 / Step 8D.1's (`player_pipeline_readiness.groups`, `player_baselines.subgroups`):
      back_to_back      rest_days < 1.5. rest_days = days since the player's PREVIOUS BOX-SCORE LISTING
                        (played or DNP), not the team's calendar schedule. No prior listing: indeterminate.
      low_minutes_l10   minutes_l10_mean < 15 ("low") else "rotation". No minutes in the window: indeterminate.
      dnp_l10           dnp_last_10_team_games: 0 | 1-3 | 4+. No prior listing at all: indeterminate (a zero
                        count of nothing is not "no DNPs").
      team_changed_l10  team_changed_l10 over the last 10 stored appearances. No appearance: indeterminate; a
                        "no change" with an unstored appearance (history gap) in the window: indeterminate,
                        because the gap's team is unknown.
    Nothing here is a model input or alters a prediction. Values are copied with the labels for audit.
    """
    f, w = sample.features, sample.window_reasons
    listed = f.get("listed_last_10") or 0.0
    rest, mins, dnp, changed = f.get("rest_days"), f.get("minutes_l10_mean"), f.get("dnp_last_10_team_games"), \
        f.get("team_changed_l10")
    gap = pf.FEATURE_HISTORY_GAP in (w.get(10) or [])
    labels = {
        "back_to_back": INDETERMINATE if rest is None else ("back_to_back" if rest < 1.5 else "rested"),
        "low_minutes_l10": INDETERMINATE if mins is None else ("low" if mins < 15 else "rotation"),
        "dnp_l10": INDETERMINATE if not listed or dnp is None else
                   ("0" if dnp == 0 else "1-3" if dnp <= 3 else "4+"),
        "team_changed_l10": INDETERMINATE if not (f.get("appearances_l10") or 0) or changed is None else
                            ("changed" if changed else (INDETERMINATE if gap else "same")),
    }
    return {"schema": SUBGROUP_LABEL_SCHEMA, "status": "assembled", "labels": labels,
            "values": {"rest_days": rest, "minutes_l10_mean": mins, "dnp_last_10_team_games": dnp,
                       "team_changed_l10": changed, "listed_last_10": listed,
                       "appearances_l10": f.get("appearances_l10"), "l10_window_reasons": list(w.get(10) or [])}}


def exception_scope(listed: Sequence[str], history: "History") -> Dict[str, Any]:
    """B5 scoping of the unreconciled games a base release lists (never filtered, never removed).

    The frozen Step 8B/8C eligibility rules (`player_eligibility.evaluate_rows`, identical for the
    LightGBM and 8B pipelines) already act on every classified team side, per player row:
      * open, explained (known_unresolved, provider_inconsistency): value labels excluded, rows still
        usable as feature history (each line was verified; a teammate line or totals row is missing);
      * unknown cause (unexplained, mismatched, regressed): rows unusable as history, so any feature
        window containing them is FEATURE_WINDOW_UNUSABLE and that player abstains (own team,
        earlier teams of traded players, every window length alike).
    Opponent features read team totals from `games` only, the frozen feature definition.
    A listed game is SCOPED when this inference's own reconciliation classified at least one of its
    sides that way. Anything else (not in the warehouse, no player rows, classified clean although
    the release says unreconciled) cannot be established, so the game must be refused.
    """
    from backend.services.data import player_eligibility as pe_
    seen: Dict[str, Dict[str, Optional[str]]] = {}
    for rows in history.by_athlete.values():
        for v in rows:
            o = v.observation
            if o.game_id in listed:
                seen.setdefault(o.game_id, {})[o.team_espn_id] = v.team_game_status
    known = pe_.OPEN_EXPLAINED | pe_.UNRECONCILED
    scoped = {g: sides for g, sides in seen.items() if any(st in known for st in sides.values())}
    return {"scoped": scoped, "unscoped": sorted(g for g in set(listed) if g not in scoped)}


def warehouse_release_errors(block: Dict[str, Any], runtime: Dict[str, Any], cutoff: datetime,
                             usable_until: datetime) -> List[str]:
    """Every reason the warehouse behind this inference cannot be established exactly. Empty = verified."""
    from backend.services.research import warehouse_release as wr
    if not _provenance_sealed(block):
        return ["provenance_seal"]
    base, top = block.get("base") or {}, block.get("topup") or {}
    e: List[str] = []
    if base.get("schema_version") != wr.REFERENCE_SCHEMA or not wr.reference_sealed(base):
        e.append("base_reference_seal")
    if base.get("role") != "prospective_base" or not wr.PROSPECTIVE_TAG.match(str(base.get("release_tag"))):
        e.append("base_not_a_prospective_release")
    if base.get("sqlite_sha256") == wr.FROZEN_SQLITE_SHA256:
        e.append("frozen_warehouse_used_as_base")
    pub = base.get("publication") or {}
    if not pub.get("available_at_utc") or not pub.get("release_published_at"):
        e.append("publication_evidence_missing")
    # Listed unreconciled games are historical completeness, not provenance: they are scoped per player
    # by `exception_scope` in predict_game. Only a malformed list is an integrity failure here.
    listed = base.get("unreconciled_games")
    if not isinstance(listed, list) or not all(isinstance(g, str) and re.fullmatch(r"[A-Za-z0-9_-]+", g) for g in listed):
        e.append("base_unreconciled_list_invalid")
    if not top.get("record_verifies"):
        e.append("topup_record_hash")
    if top.get("base_sqlite_sha256") != base.get("sqlite_sha256"):
        e.append("topup_base_is_not_the_release")
    if not (top.get("final_sqlite_sha256") == block.get("final_sqlite_sha256") == runtime.get("warehouse_sha256")):
        e.append("final_warehouse_sha_chain")
    if top.get("feature_cutoff_utc") != snaps.iso(cutoff) or top.get("history_usable_until_utc") != snaps.iso(usable_until):
        e.append("topup_cutoff_mismatch")
    unresolved = {q.get("game_id") for q in top.get("quarantined") or []} | {
        u.get("game_id") for u in top.get("unsettled_games") or [] if u.get("game_id")}
    for gid in top.get("added_games") or []:
        if gid in unresolved:
            e.append(f"topup_added_unresolved_game:{gid}")
        state = (top.get("plan_states") or {}).get(gid)
        if state not in ("absent", "games_row_only"):
            e.append(f"topup_added_unplanned_game:{gid}")
        src = (top.get("sources") or {}).get(gid) or {}
        needed = ("summary", "scoreboard_event") if state == "absent" else ("summary",)
        for k in needed:
            x = src.get(k) or {}
            if not x.get("sha256") or not x.get("retrieved_at"):
                e.append(f"topup_source_provenance_missing:{gid}.{k}")
    pin = block.get("window_pin") or {}
    if pin.get("pinned_release_tag") and pin["pinned_release_tag"] != base.get("release_tag"):
        e.append("window_pin_mismatch")
    return e


def write_record(root: Path, rec: Dict[str, Any]) -> Path:
    """predictions/<game>/<window>/<inferred stamp>.json, O_EXCL + 0444; one record per snapshot."""
    if not verify_record(rec):
        raise ValueError("record hash does not verify")
    gid, w = rec["game"]["game_id"], rec["snapshot"]["window"]
    if not re.fullmatch(r"\d+", gid) or not re.fullmatch(r"[A-Za-z0-9_-]+", w):
        raise ValueError("bad identifiers")
    d = root / "predictions" / gid / w
    for f in d.glob("*.json") if d.exists() else []:
        if json.loads(f.read_text())["snapshot"]["sha256"] == rec["snapshot"]["sha256"]:
            raise DuplicateRecord("this snapshot already has a prediction record")
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{snaps.parse_time(rec['inferred_at_utc']).strftime('%Y%m%dT%H%M%SZ')}.json"
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    except FileExistsError:
        raise DuplicateRecord(f"{p.name} already exists")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    return p


def runtime_info(git_sha: Optional[str] = None) -> Dict[str, Any]:
    import lightgbm
    return {"python": platform.python_version(), "lightgbm": lightgbm.__version__, "numpy": np.__version__,
            "code_commit": git_sha}
