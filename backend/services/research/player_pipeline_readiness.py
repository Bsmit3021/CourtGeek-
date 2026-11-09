"""Step 8D.0: prediction-pipeline readiness. RESEARCH_ONLY and provisional.

Nothing here trains, tunes or selects a model, and nothing reads the test
split. The frozen 8B/8C artifacts are loaded as they are and checked:

1. Candidate reconciliation. The 8C.3 pregame candidate rule (earlier box
   scores only) is compared with the box-score population on training and
   validation games. Rows the rule misses, and candidates absent from the
   target box score, are put in evidence categories. An absent candidate is
   never labelled a DNP: no roster, injury or inactive snapshot exists for
   these dates, so his availability stays ``unknown``. Retrospective evidence
   (where he was next listed) is marked as such and may only describe, never
   label or feed a model.
2. Population compatibility. The conditional minutes/stat models were trained
   on appearances with a full valid L10 window; the participation model on a
   wider population. The joint population is the participation population
   restricted to the conditional models' pregame conditions, so P(play) and
   E[stat | play] are scored on the same rows.
3. Artifact reload. Every frozen model is loaded from its file and must
   reproduce its own stored validation predictions; the 8B baselines are
   rebuilt from their stored parameters and windows.
4. A validation-only dry run of the unconditional pipeline,
   E[stat] = P(play) * E[stat | play], against the 8B pipeline built the
   same way, on identical rows.
"""
from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import opponent_features as of
from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import player_participation_lgbm as pp
from backend.services.research import player_stats_lgbm as ps

VERSION = "player-pipeline-readiness-8d0.1"
LABEL = pb.LABEL
STATS = ("minutes", "pts", "reb", "ast")
WINDOW = 10
#: Step 8B selections (selection.json); `*_x_minutes` multiplies by the selected minutes baseline (minutes_l5).
BASELINE_8B = {"participation": "logistic", "minutes": "minutes_l5", "pts": "pts_l10",
               "reb": "reb_rate_l10_x_minutes", "ast": "ast_rate_l10_x_minutes"}
LIGHTGBM = {"participation": "8C.3 lightgbm_none", "minutes": "8C.1 lightgbm (L1, conditional median)",
            "pts": "8C.2 lightgbm_l2_full", "reb": "8C.2 lightgbm_l2_full", "ast": "8C.2 lightgbm_l2_full"}
STAT_VARIANT = "l2_full"
#: Stored predictions are written with 6 (8C.1/8C.2) or 8 (8C.3) decimals.
REPRODUCE_TOLERANCE = 1e-6
DNP_CLASSES = ("coach_decision", "injury_or_illness", "rest", "suspension", "not_with_team", "unspecified")


class LeakageError(pf.LeakageError):
    pass


def dnp_class(reason: Optional[str]) -> str:
    """Coarse class of a box-score DNP reason (pregame-known for *earlier* games only)."""
    if reason is None or not reason.strip():
        return "unspecified"
    r = reason.upper()
    if "COACH" in r:
        return "coach_decision"
    if r.strip() == "REST":
        return "rest"
    if "SUSPEND" in r:
        return "suspension"
    if any(t in r for t in ("NOT WITH TEAM", "PERSONAL", "TRADE", "G LEAGUE", "TWO-WAY")):
        return "not_with_team"
    return "injury_or_illness"


def boundary(config: pb.Config) -> dt.datetime:
    return config.boundaries[1]


def assert_pre_test(items: Sequence[pb.Item], config: pb.Config) -> None:
    end = boundary(config)
    late = [i.key for i in items if i.sample.start >= end]
    if late:
        raise LeakageError(f"{len(late)} rows at or after validation_end reached a readiness check: {late[:3]}")


def pre_test(items: Sequence[pb.Item], config: pb.Config) -> List[pb.Item]:
    end = boundary(config)
    return [i for i in items if i.sample.start < end]


# --------------------------------------------------------------------------- 1. candidate reconciliation


@dataclass(frozen=True)
class Listing:
    start: dt.datetime
    game_id: str
    team_id: int
    did_not_play: bool


def timelines(items: Sequence[pb.Item]) -> Dict[str, List[Listing]]:
    out: Dict[str, List[Listing]] = defaultdict(list)
    for i in items:
        o = i.verdict.observation
        if o.franchise_game:
            out[o.athlete_id].append(Listing(i.sample.start, o.game_id, o.team_id, o.did_not_play))
    for rows in out.values():
        rows.sort(key=lambda r: (r.start, r.game_id))
    return dict(out)


def _last_before(rows: List[Listing], t: dt.datetime) -> Optional[Listing]:
    k = bisect.bisect_right([r.start for r in rows], t)
    return rows[k - 1] if k else None


def _first_after(rows: List[Listing], t: dt.datetime) -> Optional[Listing]:
    k = bisect.bisect_right([r.start for r in rows], t)
    return rows[k] if k < len(rows) else None


def last_status(prev: Optional[Listing], reasons: Dict[Tuple[str, str], Optional[str]], athlete: str) -> str:
    """Pregame evidence: what his most recent earlier box-score line said."""
    if prev is None:
        return "never_listed"
    if not prev.did_not_play:
        return "played"
    return f"dnp_{dnp_class(reasons.get((prev.game_id, athlete)))}"


def missed_reason(item: pb.Item, timeline: List[Listing], schedule, window: int) -> str:
    """Why the pregame rule (pp.CANDIDATE_RULE) did not produce a labelled row. Pregame evidence only."""
    o = item.verdict.observation
    usable = item.sample.cutoff - pf.POSTGAME_LAG
    prev = _last_before(timeline, usable)
    if prev is None:
        return "no_earlier_listing"
    if not any(r.team_id == o.team_id and r.start <= usable for r in timeline):
        return "first_listing_with_team"            # new signing, trade or two-way call-up
    if prev.team_id != o.team_id:
        return "latest_listing_other_team"          # returned after a stint elsewhere
    games = schedule.get(o.team_id, [])
    k = bisect.bisect_right([s for s, _ in games], usable)
    recent = {g for _, g in games[max(0, k - window):k]}
    if prev.game_id not in recent:
        return "absent_from_team_last_10"           # long absence: injury, G League, personal
    return "other"


def retrospective(athlete: str, team: int, start: dt.datetime, timeline: List[Listing],
                  team_games: List[Tuple[dt.datetime, str]], horizon: dt.datetime) -> Dict[str, Any]:
    """Where he was next listed, using later pre-test box scores only. Describes; never labels."""
    nxt = _first_after(timeline, start)
    if nxt is None or nxt.start >= horizon:
        return {"category": "not_listed_again_before_validation_end", "team_games_until_next": None}
    starts = [s for s, _ in team_games]
    between = bisect.bisect_left(starts, nxt.start) - bisect.bisect_right(starts, start)
    if nxt.team_id != team:
        return {"category": "next_listed_by_other_team", "team_games_until_next": between}
    return {"category": "returned_to_same_team", "team_games_until_next": between}


def missed_records(rows: Sequence[pb.Item], every: Sequence[pb.Item], config: pb.Config,
                   window: int = WINDOW) -> List[Dict[str, Any]]:
    """Labelled rows the pregame rule does not produce, with the pregame reason."""
    assert_pre_test(every, config)
    assert_pre_test(rows, config)
    listed, schedule, history = pp._listings(every)
    tl = timelines(every)
    pools: Dict[Tuple[int, str], set] = {}
    out = []
    for i in rows:
        o = i.verdict.observation
        key = (o.team_id, o.game_id)
        if key not in pools:
            pools[key] = pp._pool(o.team_id, i.sample.cutoff, listed, schedule, history, window)
        if o.athlete_id not in pools[key]:
            out.append({"key": i.key, "played": not o.did_not_play,
                        "reason": missed_reason(i, tl.get(o.athlete_id, []), schedule, window)})
    return out


def absent_records(every: Sequence[pb.Item], games: set, reasons: Dict[Tuple[str, str], Optional[str]],
                   config: pb.Config, window: int = WINDOW) -> List[Dict[str, Any]]:
    """Pregame candidates for `games` missing from that game's box score. Availability is always unknown."""
    assert_pre_test(every, config)
    listed, schedule, history = pp._listings(every)
    tl = timelines(every)
    horizon = boundary(config)
    out = []
    for team, sched in sorted(schedule.items()):
        for start, g in sched:
            if g not in games:
                continue
            for a in sorted(pp._pool(team, start, listed, schedule, history, window) - listed[(team, g)]):
                rows_a = tl.get(a, [])
                out.append({"team_id": team, "game_id": g, "athlete_id": a, "availability": "unknown",
                            "last_pregame_status": last_status(_last_before(rows_a, start - pf.POSTGAME_LAG),
                                                               reasons, a),
                            **retrospective(a, team, start, rows_a, sched, horizon)})
    return out


def reconcile_candidates(every: Sequence[pb.Item], splits: Dict[str, Sequence[pb.Item]],
                         reasons: Dict[Tuple[str, str], Optional[str]], config: pb.Config,
                         window: int = WINDOW) -> Dict[str, Any]:
    """Recall of labelled rows and categories of unlabelled candidates, per split (pre-test only)."""
    out: Dict[str, Any] = {"label": LABEL, "rule": pp.CANDIDATE_RULE, "window_team_games": window,
                           "availability_of_absent_candidates": "unknown (no roster, injury or inactive snapshot "
                                                                "exists for these dates); never treated as DNP",
                           "retrospective_note": "next-listing categories read later box scores (before "
                                                 "validation_end). They describe the gap; they are not "
                                                 "pregame information and never label a row."}
    for name, rows in splits.items():
        missed = missed_records(rows, every, config, window)
        absent = absent_records(every, {i.sample.game_id for i in rows}, reasons, config, window)
        cross: Dict[str, Counter] = defaultdict(Counter)
        gaps: Dict[str, List[int]] = defaultdict(list)
        for r in absent:
            cross[r["category"]][r["last_pregame_status"]] += 1
            if r["team_games_until_next"] is not None:
                gaps[r["category"]].append(r["team_games_until_next"])
        count = lambda recs, k, where=lambda r: True: dict(sorted(Counter(r[k] for r in recs if where(r)).items()))
        out[name] = {
            "labelled_rows": len(rows), "pregame_candidates": len(rows) - len(missed),
            "recall": (len(rows) - len(missed)) / len(rows) if rows else None,
            "missed": {"total": len(missed), "by_reason": count(missed, "reason"),
                       "played_by_reason": count(missed, "reason", lambda r: r["played"])},
            "absent_candidates": {
                "total": len(absent), "availability": "unknown",
                "by_retrospective_category": count(absent, "category"),
                "by_last_pregame_status": count(absent, "last_pregame_status"),
                "category_by_last_status": {k: dict(sorted(v.items())) for k, v in sorted(cross.items())},
                "team_games_until_next_listing_median": {k: float(np.median(v)) for k, v in sorted(gaps.items())},
            },
        }
    return out



# --------------------------------------------------------------------------- 2. population compatibility


def stat_clean(item: pb.Item, stat: str) -> bool:
    """No exclusion for `stat` other than the DNP itself (label quality: corrections, reconciliation)."""
    return set(item.verdict.reasons.get(stat, [])) <= {pe.DID_NOT_PLAY}


def joint_population(participation_rows: Sequence[pb.Item]) -> Dict[str, Any]:
    """Participation rows on which the conditional models' pregame conditions also hold."""
    ready = [i for i in participation_rows if i.sample.window_ok(WINDOW)]
    return {"ready": ready, **{s: [i for i in ready if stat_clean(i, s)] for s in STATS}}


def compatibility(participation_rows: Sequence[pb.Item], value_rows: Dict[str, Sequence[pb.Item]],
                  joint: Dict[str, Any]) -> Dict[str, Any]:
    """Counts, and the check that the conditional population is exactly the played part of the joint one."""
    p_keys = {i.key for i in participation_rows}
    not_ready = Counter()
    for i in participation_rows:
        if not i.sample.window_ok(WINDOW):
            for r in i.sample.window_reasons[WINDOW]:
                not_ready[r] += 1
    out = {"participation_rows": len(participation_rows), "ready_full_l10_window": len(joint["ready"]),
           "participation_keys_sha256": pb.keys_digest(participation_rows),
           "ready_keys_sha256": pb.keys_digest(joint["ready"]),
           "not_ready_by_window_reason": dict(sorted(not_ready.items())), "stats": {}}
    for s in STATS:
        rows = joint[s]
        played = {i.key for i in rows if not i.verdict.observation.did_not_play}
        value = {i.key for i in value_rows[s]}
        dropped = [i for i in joint["ready"] if not stat_clean(i, s)]
        codes = Counter("+".join(sorted(set(i.verdict.reasons.get(s, [])) - {pe.DID_NOT_PLAY})) for i in dropped)
        out["stats"][s] = {"joint_rows": len(rows), "played": len(played), "dnp": len(rows) - len(played),
                           "ready_excluded": len(dropped),
                           "ready_excluded_by_reason": dict(sorted(codes.items())),
                           "ready_excluded_dnp": sum(i.verdict.observation.did_not_play for i in dropped),
                           "joint_keys_sha256": pb.keys_digest(rows),
                           "value_eligible": len(value),
                           "value_eligible_outside_participation": len(value - p_keys),
                           "value_eligible_not_in_joint_played": len(value - played),
                           "joint_played_not_value_eligible": len(played - value),
                           "conditional_population_is_joint_played": value == played}
    return out


# --------------------------------------------------------------------------- 3. artifacts


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Models:
    participation: pp.ParticipationModel
    calibrator: pp.Calibrator
    logistic: Any
    minutes: pm.MinutesModel
    blend_weights: List[float]
    stats: Dict[str, ps.StatModel]
    hashes: Dict[str, str] = field(default_factory=dict)


#: Generated validation-prediction exports recorded in 8C.3's artifact_hashes.json. They are evidence for
#: the research evaluation (8D.0/8D.1 reproduction), not inputs to any model, and are not tracked in Git.
GENERATED_EXPORTS = frozenset({"predictions_validation.csv.gz"})


def load_models(dirs: Dict[str, Path], *, require_generated_exports: bool = True) -> Models:
    """Frozen artifacts as they are; no fitting. Raises if a recorded hash disagrees with a file.

    Strict by default: every file in 8C.3's artifact_hashes.json must exist and match. With
    `require_generated_exports=False` (pregame inference only) a GENERATED_EXPORTS file may be
    absent; if it is present it must still match. Models, calibrator and schemas are always required.
    """
    hashes: Dict[str, str] = {}

    def text(step: str, rel: str) -> str:
        path = dirs[step] / rel
        hashes[f"{step}/{rel}"] = sha256_file(path)
        return path.read_text()

    part_text = text("8c3", "model.txt")
    cal = json.loads(text("8c3", "calibrator.json"))
    if cal["applies_to_model_sha256"] != hashes["8c3/model.txt"]:
        raise ValueError("8C.3 calibrator does not belong to the 8C.3 model file")
    chosen = cal["chosen"]
    calibrator = pp.Calibrator(chosen, cal["calibrators"][chosen]["params"])
    recorded = json.loads((dirs["8c3"] / "artifact_hashes.json").read_text())["sha256"]
    for rel, sha in recorded.items():
        if not require_generated_exports and rel in GENERATED_EXPORTS and not (dirs["8c3"] / rel).exists():
            continue
        if sha256_file(dirs["8c3"] / rel) != sha:
            raise ValueError(f"8C.3 artifact {rel} does not match artifact_hashes.json")
    logistic_doc = json.loads(text("8b", "logistic_model.json"))["train"]
    logistic = pb.Logistic(medians=logistic_doc["medians"], means=logistic_doc["means"],
                           scales=logistic_doc["scales"], weights=logistic_doc["weights"],
                           iterations=logistic_doc["iterations"], inputs=tuple(logistic_doc["inputs"]))
    minutes_text = text("8c1", "model.txt")
    projection = json.loads(text("8c2", "minutes_projection.json"))
    if projection["minutes_model_sha256"] != hashes["8c1/model.txt"]:
        raise ValueError("8C.2 minutes projection was not made by the 8C.1 model file")
    w = projection["blend_weights_full_train"]
    stats = {s: ps.StatModel.from_string(s, STAT_VARIANT, text("8c2", f"{s}/model_{STAT_VARIANT}.txt"))
             for s in ps.TARGETS}
    return Models(pp.ParticipationModel.from_string(part_text), calibrator, logistic,
                  pm.MinutesModel.from_string(minutes_text), [w["intercept"], w["l3"], w["l5"], w["l10"]],
                  stats, hashes)


def participation_lgbm(models: Models, rows: Sequence[pb.Item]) -> np.ndarray:
    return models.calibrator.apply(models.participation.predict(rows))


def participation_8b(models: Models, rows: Sequence[pb.Item], config: pb.Config) -> np.ndarray:
    return models.logistic.predict([pb.logistic_row(i, config.frequency_alpha) for i in rows])


def extras_for(models: Models, rows: Sequence[pb.Item], opponent) -> Dict[str, Dict[str, Any]]:
    lg, bl = models.minutes.predict(rows), ps.apply_blend(models.blend_weights, rows)
    extras = {i.key: {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b)} for i, a, b in zip(rows, lg, bl)}
    for k, v in of.context(rows, *opponent).items():
        extras[k].update(v)
    return extras


def conditional_lgbm(models: Models, stat: str, rows: Sequence[pb.Item], extras) -> np.ndarray:
    return models.minutes.predict(rows) if stat == "minutes" else models.stats[stat].predict(rows, extras)


def conditional_8b(stat: str, rows: Sequence[pb.Item]) -> np.ndarray:
    minutes = lambda i: pb.window_mean(i, "minutes", 5)
    if stat == "minutes":
        fn = minutes
    else:
        fn = (pb.stat_candidates(stat, minutes))[BASELINE_8B[stat]]
    return np.array([fn(i) for i in rows], dtype=float)


def reproduce(stored: Dict[str, Dict[str, float]], rows: Sequence[pb.Item], computed: np.ndarray,
              column: str) -> Dict[str, Any]:
    """Max |computed - stored| over rows; every row must be present in the stored file."""
    missing = [i.key for i in rows if i.key not in stored]
    if missing:
        raise ValueError(f"{len(missing)} rows have no stored {column} prediction: {missing[:3]}")
    diff = np.abs(computed - np.array([stored[i.key][column] for i in rows]))
    worst = float(diff.max()) if len(diff) else 0.0
    return {"n": len(rows), "column": column, "max_abs_difference": worst, "ok": worst <= REPRODUCE_TOLERANCE}


# --------------------------------------------------------------------------- 4. validation dry run


def outcome(item: pb.Item, stat: str) -> float:
    """Unconditional outcome: the stat if he appeared, 0 if he did not play."""
    return 0.0 if item.verdict.observation.did_not_play else item.y(stat)


def regression_calibration(y: np.ndarray, p: np.ndarray, bins: int = 10) -> Dict[str, Any]:
    order = np.argsort(p, kind="stable")
    table = []
    for chunk in np.array_split(order, bins):
        if len(chunk):
            table.append({"n": int(len(chunk)), "mean_predicted": float(p[chunk].mean()),
                          "mean_observed": float(y[chunk].mean())})
    slope = float(np.polyfit(p, y, 1)[0]) if len(p) > 2 and np.ptp(p) > 0 else None
    return {"deciles": table, "ols_slope_observed_on_predicted": slope,
            "max_decile_abs_gap": max(abs(t["mean_predicted"] - t["mean_observed"]) for t in table)}


def groups(item: pb.Item, candidate: Dict[str, bool], config: pb.Config, starts) -> List[str]:
    f = item.sample.features
    dnp = f["dnp_last_10_team_games"] or 0
    out = pb.subgroups(item, config, starts)
    out += ["dnp_l10_none" if dnp == 0 else "dnp_l10_1_3" if dnp <= 3 else "dnp_l10_4_plus",
            "team_changed_l10" if f["team_changed_l10"] else "same_team_l10",
            "pregame_candidate" if candidate.get(item.key) else "box_score_only"]
    if f["rest_days"] is not None:
        out.append("back_to_back" if f["rest_days"] < 1.5 else "rested")
    return out


def subgroup_table(rows, y, preds: Dict[str, np.ndarray], challenger: str, reference: str, candidate,
                   config: pb.Config, starts) -> Dict[str, Any]:
    idx_by: Dict[str, List[int]] = defaultdict(list)
    for k, i in enumerate(rows):
        for g in groups(i, candidate, config, starts):
            idx_by[g].append(k)
    out = {}
    for g, idx in sorted(idx_by.items()):
        a, b = pb.regression_metrics(y[idx], preds[challenger][idx]), pb.regression_metrics(y[idx], preds[reference][idx])
        out[g] = {"n": len(idx), "reliable": len(idx) >= config.min_reliable_subgroup,
                  "rmse_difference": a["rmse"] - b["rmse"], "mae_difference": a["mae"] - b["mae"],
                  challenger: a, reference: b}
    return out


def dry_run(models: Models, participation_rows: Sequence[pb.Item], joint: Dict[str, Any], opponent,
            candidate: Dict[str, bool], config: pb.Config, starts, reps: int, seed: int, *,
            allow_test: bool = False) -> Dict[str, Any]:
    """Participation on the joint population, then conditional and unconditional stats.

    Validation only unless `allow_test`, which only the Step 8D.1 one-shot evaluation passes.
    """
    if not allow_test:
        assert_pre_test(participation_rows, config)
    bins = config.calibration_bins
    ready = joint["ready"]
    out: Dict[str, Any] = {"label": LABEL, "split": "validation", "stats": {}}

    y = pp.labels(ready)
    pl, p8 = participation_lgbm(models, ready), participation_8b(models, ready, config)
    out["participation_on_joint_population"] = {
        "n": len(ready), "lightgbm": pp.metrics(y, pl, bins), "step8b_logistic": pp.metrics(y, p8, bins),
        "lightgbm_vs_step8b": pp.paired_bootstrap(ready, y, pl, p8, bins, reps, seed)}
    rest = [i for i in participation_rows if not i.sample.window_ok(WINDOW)]
    if rest:
        yr = pp.labels(rest)
        out["participation_outside_joint_population"] = {
            "n": len(rest), "lightgbm": pp.metrics(yr, participation_lgbm(models, rest), bins),
            "step8b_logistic": pp.metrics(yr, participation_8b(models, rest, config), bins)}

    extras = extras_for(models, ready, opponent)
    p_by_key = {i.key: (a, b) for i, a, b in zip(ready, pl, p8)}
    for s in STATS:
        rows = joint[s]
        p_l = np.array([p_by_key[i.key][0] for i in rows])
        p_b = np.array([p_by_key[i.key][1] for i in rows])
        c_l, c_b = conditional_lgbm(models, s, rows, extras), conditional_8b(s, rows)
        yu = np.array([outcome(i, s) for i in rows])
        played = np.array([not i.verdict.observation.did_not_play for i in rows])
        preds = {"lightgbm_pipeline": p_l * c_l, "step8b_pipeline": p_b * c_b,
                 "lightgbm_p_x_8b_conditional": p_l * c_b, "8b_p_x_lightgbm_conditional": p_b * c_l,
                 "lightgbm_conditional_only": c_l}
        rp = [i for i, m in zip(rows, played) if m]
        yc = yu[played]
        out["stats"][s] = {
            "joint_rows": len(rows), "played": int(played.sum()), "dnp": int((~played).sum()),
            "conditional": {"n": int(played.sum()),
                            "lightgbm": pb.regression_metrics(yc, c_l[played]),
                            "step8b": pb.regression_metrics(yc, c_b[played]),
                            "lightgbm_vs_step8b": pm.paired_bootstrap(rp, yc, c_l[played], c_b[played], reps, seed)},
            "unconditional": {name: pb.regression_metrics(yu, p) for name, p in preds.items()},
            "unconditional_lightgbm_vs_step8b": pm.paired_bootstrap(rows, yu, preds["lightgbm_pipeline"],
                                                                    preds["step8b_pipeline"], reps, seed),
            "unconditional_calibration": {"lightgbm_pipeline": regression_calibration(yu, preds["lightgbm_pipeline"]),
                                          "step8b_pipeline": regression_calibration(yu, preds["step8b_pipeline"])},
            "unconditional_subgroups": subgroup_table(rows, yu, preds, "lightgbm_pipeline", "step8b_pipeline",
                                                      candidate, config, starts),
        }
    return out


def missing_inputs(models: Models, rows: Sequence[pb.Item], extras) -> Dict[str, Any]:
    """Share of rows with a missing (NaN) value per model input; LightGBM routes NaN by its learned default."""
    out = {}
    for name, X in (("participation", pp.matrix(rows)), ("minutes", pm.matrix(rows))):
        out[name] = {n: float(np.isnan(X[:, j]).mean()) for j, n in enumerate(
            pp.FEATURES if name == "participation" else pm.FEATURES) if np.isnan(X[:, j]).any()}
    for s, model in models.stats.items():
        X = ps.stat_matrix(rows, s, extras, model.names)
        out[s] = {n: float(np.isnan(X[:, j]).mean()) for j, n in enumerate(model.names) if np.isnan(X[:, j]).any()}
    return {"rows": len(rows), "nan_share_by_input": out}


# --------------------------------------------------------------------------- 5. the Step 8D protocol


def protocol(model_hashes: Dict[str, str], test_digests: Dict[str, str]) -> Dict[str, Any]:
    """The Step 8D evaluation protocol. Its SHA-256 is recorded before the test split is opened."""
    reps, seed = 2000, 8031
    return {
        "label": LABEL, "version": "step8d-protocol-2", "status": "frozen before any test scoring",
        "scope": ("One-shot independent evaluation of the frozen 8C pipeline against the frozen 8B pipeline on "
                  "the frozen test split. Population is conditional on the historical box score (as in 8B/8C): "
                  "no roster or injury snapshot exists for the test dates. It is not an evaluation of a live "
                  "pregame deployment."),
        "frozen_inputs": {"model_files_sha256": model_hashes, "test_keys_sha256": test_digests,
                          "warehouse": "the same SQLite SHA-256 as every upstream step",
                          "refitting": "none: training-split models exactly as stored (no train+validation refit)"},
        "test_window": {"first": "2026-04-14", "last": "2026-11-07",
                        "composition": "2025-26 play-in and playoffs, then the opening weeks of 2026-27; "
                                       "validation contained neither, so both are reported as subgroups"},
        "population": {
            "participation": "8B participation eligibility (franchise box-score row, athlete listed earlier, "
                             "no history gap or unusable L10 window)",
            "joint_ready": "participation rows whose L10 appearance window is complete and valid (the "
                           "conditional models' pregame condition)",
            "per_stat": "joint_ready rows with no exclusion for the stat other than the DNP itself",
            "conditional": "the played rows of per_stat; must equal the 8B value-eligible test rows exactly "
                           "(checked before any metric is computed)",
            "absent_candidates": "not scored: availability unknown, never imputed as DNP",
        },
        "predictions": {
            "lightgbm_pipeline": "P(play) 8C.3 lightgbm_none x conditional (minutes: 8C.1; PTS/REB/AST: 8C.2 "
                                 "lightgbm_l2_full fed the 8C.1 projection and the full-train blend)",
            "step8b_pipeline": f"P(play) 8B logistic x 8B selected conditional ({BASELINE_8B})",
            "secondary": ["lightgbm_p_x_8b_conditional", "8b_p_x_lightgbm_conditional",
                          "lightgbm_conditional_only (ignores participation)"],
            "unconditional_outcome": "the stat if he appeared (verified zero-minute included), 0 if DNP",
        },
        "pre_scoring_gates": [
            "warehouse integrity checks pass; SQLite SHA-256 equals every upstream step",
            "test key digests equal 8B/8C.1/8C.2/8C.3 for every target",
            "each frozen model file matches its recorded SHA-256 and reproduces its stored validation "
            "predictions within 1e-6 in the same code path that will score the test split",
            "conditional population equals the joint played population on validation",
            "this protocol's SHA-256 is recorded in the output before the test split is read",
            "CI research job (LightGBM required) is green on the evaluated commit",
        ],
        "metrics": {
            "participation": {"primary": "log loss", "secondary": ["Brier", "ECE (10 equal-width bins)", "AUC",
                                                                   "reliability table with bin counts"]},
            "conditional": {"minutes": {"primary": "MAE (8C.1 is an L1 / median model)", "secondary": ["RMSE", "bias"]},
                            "pts_reb_ast": {"primary": "RMSE (L2 / mean models)", "secondary": ["MAE", "bias"]}},
            "unconditional": {"primary": "RMSE (squared error is proper for an expectation)",
                              "secondary": ["MAE", "bias", "decile calibration table", "OLS slope of observed on "
                                                                                       "predicted"]},
        },
        "uncertainty": {"method": "paired bootstrap resampling whole games", "reps": reps, "seed": seed,
                        "interval": "95% percentile", "difference": "LightGBM minus 8B (negative is better)"},
        "subgroups": {"groups": ["home/away", "low vs rotation minutes (L10 < 15)", "regular season / play-in / "
                                 "playoffs", "early season (first 30 days)", "DNP in last 10 (0, 1-3, 4+)",
                                 "team changed in last 10", "back-to-back", "pregame candidate vs box-score only"],
                      "reliable_min_n": 200,
                      "rule": "reported for every group; only groups with n >= 200 count toward a decision"},
        "decision": {
            "difference": "d = metric(LightGBM pipeline) - metric(8B pipeline); lower is better for every primary "
                          "metric, so d < 0 favours LightGBM",
            "interval": "2.5th and 97.5th percentiles of d over the 2,000 game-level bootstrap draws (seed 8031); "
                        "the point estimate is d on the full test population",
            "endpoint_states": {"better": "upper bound < 0 (strictly)", "worse": "lower bound > 0 (strictly)",
                                "not_shown": "the interval contains 0, including an endpoint exactly at 0"},
            "primary_endpoints": ["participation log loss (participation population)",
                                  "unconditional RMSE: minutes, PTS, REB, AST (per-stat joint population)"],
            "thresholds_use": "ECE, decile gap and subgroup checks use point estimates on the test population; "
                              "subgroups with n < 200 are reported and ignored for the decision",
            "order": "evaluate NO_GO first, then GO; anything that is neither is INCONCLUSIVE",
            "NO_GO": ["any pre-scoring gate fails (the test split is then not scored)",
                      "any primary endpoint is worse",
                      "participation log loss is not better (worse or not_shown)"],
            "GO": ["every pre-scoring gate passed",
                   "participation log loss is better",
                   "no primary endpoint is worse",
                   "at least 3 of the 4 unconditional RMSE endpoints are better",
                   "participation ECE (10 equal-width bins) <= 0.03",
                   "for every stat, max |mean predicted - mean observed| over prediction deciles of the LightGBM "
                   "pipeline <= 0.10 x mean observed outcome",
                   "no reliable subgroup where (LightGBM RMSE - 8B RMSE) / 8B RMSE > 0.05 for any stat"],
            "INCONCLUSIVE": "neither NO_GO nor GO: 8B stays the reference; the test split is still spent",
        },
        "prior_test_exposure": {
            "step8b": "Step 8B computed test metrics once for its selected baselines (logistic, minutes_l5, "
                      "pts_l10, reb/ast rate x minutes_l5) and stored test predictions with labels "
                      "(predictions.csv.gz). Those numbers are fixed; 8B is not re-scored or re-selected.",
            "accidental_exposures_step8d0": [
                "one test row of the 8B predictions file (its label and 8B logistic probability) was printed",
                "the 8B REPORT.md line with the 8B rebounds baseline test metrics (MAE about 1.96) was printed",
            ],
            "lightgbm_models": "no 8C model was scored, tuned or selected on the test split",
            "nature_of_evaluation": "a prespecified, one-shot challenger comparison of frozen models; NOT a "
                                    "perfectly blind holdout, because 8B test results exist and two were seen",
        },
        "rules": ["the test split is scored once; no model, threshold, calibration or population change after "
                  "it is read", "no model reselection, retuning, recalibration or refitting after the test "
                  "evaluation, whatever the result", "a bug found after scoring is reported with both results; nothing is re-selected",
                  "every metric is reported, including failures", "no sportsbook data as an input",
                  "test predictions stay out of commits; nothing is published"],
        "known_limitations": [
            "box-score-conditional population: players absent from the test box scores are not scored",
            "no point-in-time capture: every historical row was backfilled and may include later corrections",
            "8B baselines already had their test metrics computed once in Step 8B; their numbers are fixed",
            "the 8C.1 minutes model estimates a conditional median, so P(play) x minutes is not an exact mean",
        ],
    }
