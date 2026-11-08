"""Step 8D.1: one-shot frozen-test evaluation under protocol step8d-protocol-2. RESEARCH_ONLY.

Scores the frozen 8C LightGBM pipeline and the frozen 8B pipeline on the test
split exactly as protocol.json specifies, then applies its decision rules
mechanically (NO_GO first, then GO, else INCONCLUSIVE). Nothing is fitted,
tuned, calibrated or selected here.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

import numpy as np

from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import player_participation_lgbm as pp
from backend.services.research import player_pipeline_readiness as pr

VERSION = "player-pipeline-evaluation-8d1.1"
LABEL = pb.LABEL
PROTOCOL_VERSION = "step8d-protocol-2"
RELIABLE_MIN_N = 200
ECE_MAX = 0.03
DECILE_GAP_MAX = 0.10
SUBGROUP_RMSE_MAX = 0.05
MIN_RMSE_BETTER = 3


def state(lo: float, hi: float) -> str:
    """Protocol endpoint state for a (LightGBM - 8B) interval; lower is better."""
    if hi < 0:
        return "better"
    if lo > 0:
        return "worse"
    return "not_shown"


def exclusions(test_rows: Sequence[pb.Item], participation: Sequence[pb.Item], joint: Dict[str, Any]) -> Dict[str, Any]:
    """Machine-readable reasons a franchise test row is not in each evaluated population."""
    p_keys = {i.key for i in participation}
    out: Dict[str, Any] = {}
    reasons: Dict[str, int] = {}
    for i in test_rows:
        if i.key in p_keys:
            continue
        codes = list(i.verdict.reasons.get("participation", []))
        codes += [r for r in i.sample.window_reasons[10] if r in pb.WINDOW_DEFECTS]
        if not codes and not (i.sample.features["listed_last_10"] or 0) >= 1:
            codes.append("no_earlier_listing")
        k = "+".join(sorted(set(codes))) or "unexplained"
        reasons[k] = reasons.get(k, 0) + 1
    out["participation"] = {"franchise_test_rows": len(test_rows), "evaluated": len(participation),
                            "excluded_by_reason": dict(sorted(reasons.items()))}
    window: Dict[str, int] = {}
    for i in participation:
        if not i.sample.window_ok(pr.WINDOW):
            k = "+".join(sorted(i.sample.window_reasons[pr.WINDOW]))
            window[k] = window.get(k, 0) + 1
    for s in pr.STATS:
        dropped: Dict[str, int] = {}
        for i in joint["ready"]:
            if not pr.stat_clean(i, s):
                k = "+".join(sorted(set(i.verdict.reasons.get(s, [])) - {pr.pe.DID_NOT_PLAY}))
                dropped[k] = dropped.get(k, 0) + 1
        out[s] = {"participation_rows": len(participation), "excluded_window_by_reason": dict(sorted(window.items())),
                  "excluded_label_quality_by_reason": dict(sorted(dropped.items())), "evaluated": len(joint[s])}
    return out


def score(models: pr.Models, participation: Sequence[pb.Item], joint: Dict[str, Any], opponent,
          candidate: Dict[str, bool], config: pb.Config, starts, reps: int, seed: int) -> Dict[str, Any]:
    bins = config.calibration_bins
    y = pp.labels(participation)
    pl, p8 = pr.participation_lgbm(models, participation), pr.participation_8b(models, participation, config)
    part = {"n": len(participation), "lightgbm": pp.metrics(y, pl, bins), "step8b_logistic": pp.metrics(y, p8, bins),
            "lightgbm_vs_step8b": pp.paired_bootstrap(participation, y, pl, p8, bins, reps, seed),
            "subgroups": {}}
    idx: Dict[str, List[int]] = {}
    for k, i in enumerate(participation):
        for g in pr.groups(i, candidate, config, starts):
            idx.setdefault(g, []).append(k)
    for g, ix in sorted(idx.items()):
        if len(set(y[ix])) < 2:
            part["subgroups"][g] = {"n": len(ix), "reliable": False, "note": "single class"}
            continue
        a, b = pp.metrics(y[ix], pl[ix], bins), pp.metrics(y[ix], p8[ix], bins)
        part["subgroups"][g] = {"n": len(ix), "reliable": len(ix) >= RELIABLE_MIN_N,
                                "log_loss_difference": a["log_loss"] - b["log_loss"],
                                "lightgbm": {m: a[m] for m in ("log_loss", "brier", "auc")} | {"ece": a["calibration"]["ece"]},
                                "step8b_logistic": {m: b[m] for m in ("log_loss", "brier", "auc")} | {"ece": b["calibration"]["ece"]}}
    out = pr.dry_run(models, participation, joint, opponent, candidate, config, starts, reps, seed,
                     allow_test=True)
    out["participation"] = part
    out["split"] = "test"
    return out


def decide(results: Dict[str, Any], gates_passed: bool) -> Dict[str, Any]:
    """Protocol step8d-protocol-2 decision rules, applied mechanically."""
    b = results["participation"]["lightgbm_vs_step8b"]
    endpoints = {"participation_log_loss": state(*b["log_loss_difference_ci95"])}
    for s in pr.STATS:
        endpoints[f"{s}_unconditional_rmse"] = state(*results["stats"][s]["unconditional_lightgbm_vs_step8b"]["rmse_difference_ci95"])
    ece = results["participation"]["lightgbm"]["calibration"]["ece"]
    gaps, subgroups = {}, {}
    for s in pr.STATS:
        cal = results["stats"][s]["unconditional_calibration"]["lightgbm_pipeline"]
        mean_obs = sum(t["n"] * t["mean_observed"] for t in cal["deciles"]) / sum(t["n"] for t in cal["deciles"])
        gaps[s] = {"max_decile_gap": cal["max_decile_abs_gap"], "mean_observed": mean_obs,
                   "ratio": cal["max_decile_abs_gap"] / mean_obs, "ok": cal["max_decile_abs_gap"] <= DECILE_GAP_MAX * mean_obs}
        bad = {g: v["rmse_difference"] / v["step8b_pipeline"]["rmse"]
               for g, v in results["stats"][s]["unconditional_subgroups"].items()
               if v["reliable"] and v["rmse_difference"] / v["step8b_pipeline"]["rmse"] > SUBGROUP_RMSE_MAX}
        subgroups[s] = bad
    rmse_better = sum(endpoints[f"{s}_unconditional_rmse"] == "better" for s in pr.STATS)
    no_go = {"pre_scoring_gate_failed": not gates_passed,
             "any_primary_endpoint_worse": any(v == "worse" for v in endpoints.values()),
             "participation_log_loss_not_better": endpoints["participation_log_loss"] != "better"}
    go = {"every_gate_passed": gates_passed,
          "participation_log_loss_better": endpoints["participation_log_loss"] == "better",
          "no_primary_endpoint_worse": not any(v == "worse" for v in endpoints.values()),
          "at_least_3_of_4_rmse_better": rmse_better >= MIN_RMSE_BETTER,
          "participation_ece_le_0_03": ece <= ECE_MAX,
          "decile_gap_le_10pct_every_stat": all(g["ok"] for g in gaps.values()),
          "no_reliable_subgroup_over_5pct": not any(subgroups.values())}
    verdict = "NO_GO" if any(no_go.values()) else "GO" if all(go.values()) else "INCONCLUSIVE"
    return {"label": LABEL, "protocol_version": PROTOCOL_VERSION, "order": "NO_GO checked first, then GO",
            "endpoint_states": endpoints, "unconditional_rmse_better_count": rmse_better,
            "participation_ece": ece, "decile_gaps": gaps, "subgroups_over_5pct": subgroups,
            "no_go_conditions": no_go, "go_conditions": go, "verdict": verdict}
