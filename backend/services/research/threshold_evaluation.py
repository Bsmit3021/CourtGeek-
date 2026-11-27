"""WP-F.3: independent evaluation of the frozen threshold-probability models.

RESEARCH_ONLY. This step reads the reserved test split **once**, against
criteria written down and hashed before the first test outcome is touched.
Passing here does not authorise publication: it decides eligibility for
prospective validation, which is a separate window under
`prospective_protocol` and has not been run.

What "independent" does and does not mean here
----------------------------------------------
The test split is an **independent chronological holdout**: 3,975 player-games
per statistic that no WP-F.2A, F.2B.1 or F.2B.2 step fitted, tuned, selected
on or calibrated against. That is a real guarantee and it is the strongest
one available from history.

It is **not a prospective forecast**. Nothing in it was issued before a game.
The games were already played when the model was built, the warehouse holds
their final box scores, and the only thing standing between the model and
those outcomes is the discipline of the split. A prospective forecast is
written to immutable storage before tip-off and cannot be re-derived; this is
a replay. `RESULT_KIND` says so on every artifact, and
`assert_not_prospective` refuses to let an artifact from this module be
labelled as a forecast that was issued.

The freeze comes first, and it binds
------------------------------------
`freeze()` records the model artifact hashes, the feature definitions, the
hyperparameters, the threshold grids, the calibration protocol digest, the
eligibility rules, the baseline configurations, the reserved test digest, and
the **acceptance criteria**, then hashes the whole document. `evaluate()`
takes that document and refuses to run unless its digest still matches and
every artifact still hashes to what was frozen.

The point is not ceremony. A criterion chosen after seeing a result is not a
criterion, and a model swapped after a disappointing test is not the model
that was tested. Both become detectable rather than deniable.

Tiered reliability is reported with its support, or not at all
-------------------------------------------------------------
A probability tier is only meaningful if enough distinct games sit in it. The
high tiers are exactly where a reader is most tempted and the sample is
thinnest, so `TIERS` carries a minimum row count and a minimum distinct-game
count, and a tier below either is reported as `qualified: false` with its
counts shown rather than as a rate. An estimated 85% is a model's estimate;
`tier_table` never calls an observed frequency a success rate.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import prospective_protocol as pr
from backend.services.research import threshold_calibration as tc
from backend.services.research import threshold_dataset as td
from backend.services.research import threshold_probability as tp

VERSION = "threshold-evaluation-f3.1"
LABEL = "RESEARCH_ONLY"
#: What the numbers in this module are. Never "forecast", never "issued".
RESULT_KIND = "independent_chronological_holdout"
PROSPECTIVE = False
TARGETS = tp.TARGETS
PRIMARY_ARM = "no_minutes_all_train"
CALIBRATION_METHOD = "none"
VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")
EPS = tp.EPS


class FreezeViolation(ValueError):
    """The thing being evaluated is not the thing that was frozen."""


class ProspectiveMisrepresentation(ValueError):
    """A holdout replay was about to be described as an issued forecast."""


# --------------------------------------------------------------- acceptance criteria


@dataclass(frozen=True)
class Criteria:
    """Predeclared, hashed before any test outcome is read.

    Every bound here is set from WP-F.2B.1 and WP-F.2B.2 validation numbers
    and from the project's own existing gates, not from the test split.
    """
    #: Both references must be beaten with a game-clustered interval that
    #: excludes zero. Beating the marginal rate alone is not evidence of skill.
    must_beat: Tuple[str, ...] = ("normal_l10", "train_rate")
    #: `prospective_protocol.ECE_MAX`, the project's existing calibration gate.
    max_ece: float = pr.ECE_MAX
    #: The monotone contract is the model's defining promise; any breach fails.
    max_monotonicity_violations: int = 0
    #: Test log loss may exceed validation log loss by at most this fraction
    #: before the result is treated as drift rather than as performance.
    max_log_loss_degradation: float = 0.10
    #: A tier is reported as a rate only with this much support.
    min_tier_rows: int = 500
    min_tier_games: int = 100
    #: A threshold is servable only with this much test support.
    min_threshold_rows: int = 200
    #: A subgroup is read as evidence only above this; `prospective_protocol`'s.
    min_subgroup_rows: int = pr.RELIABLE_N
    #: A subgroup may not lose to the reference by more than this.
    max_subgroup_reference_loss: float = 0.0

    def document(self) -> Dict[str, Any]:
        return {
            "declared_before_test_access": True,
            "thresholds": asdict(self),
            "FAIL": [
                "any monotonicity violation on the test grids",
                f"expected calibration error above {self.max_ece}",
                "failure to beat normal_l10 on log loss with a game-clustered CI excluding zero",
                "failure to beat train_rate on log loss with a game-clustered CI excluding zero",
                f"test log loss worse than validation by more than {self.max_log_loss_degradation:.0%}",
            ],
            "PASS": [
                "every FAIL condition absent",
                "both references beaten with intervals excluding zero",
                f"at least one probability tier qualified at >= {self.min_tier_rows} rows "
                f"and >= {self.min_tier_games} distinct games",
                "no qualified subgroup worse than the reference",
            ],
            "INCONCLUSIVE": ["neither PASS nor FAIL is fully met"],
            "what_a_pass_authorises": (
                "eligibility to enter prospective validation under prospective_protocol. "
                "NOT publication, NOT an Action Pill, NOT a public probability. A public "
                "forecast requires a prospective GO, which no window has produced."),
            "per_statistic": ("PTS, REB and AST are judged separately; a pass on one never "
                              "authorises another"),
        }


# --------------------------------------------------------------- probability tiers


#: Reported for OVER. The same edges are applied to UNDER by evaluating
#: 1 - p, because a reader of an UNDER row is owed the same table.
TIERS: Tuple[Tuple[float, float], ...] = (
    (0.50, 0.65), (0.65, 0.75), (0.75, 0.85), (0.85, 0.95), (0.95, 1.00))


def tier_table(p: np.ndarray, y: np.ndarray, game_ids: Sequence[str], item_keys: Sequence[str],
               criteria: Criteria, *, reps: int = 1000, seed: int = 8033) -> List[Dict[str, Any]]:
    """Observed frequency per tier, with its support and a clustered interval.

    The interval resamples whole games, so the 28 threshold rows of one
    player-game never act as 28 independent confirmations of a tier.
    """
    p = np.asarray(p, dtype=float)
    y = np.asarray(y, dtype=float)
    games = np.asarray(game_ids)
    out: List[Dict[str, Any]] = []
    for low, high in TIERS:
        mask = (p >= low) & (p < high) if high < 1.0 else (p >= low) & (p <= 1.0)
        n = int(mask.sum())
        distinct_games = int(len(set(games[mask].tolist()))) if n else 0
        distinct_player_games = int(len({k for k, m in zip(item_keys, mask) if m})) if n else 0
        qualified = n >= criteria.min_tier_rows and distinct_games >= criteria.min_tier_games
        row: Dict[str, Any] = {
            "tier": [low, high], "rows": n, "distinct_games": distinct_games,
            "distinct_player_games": distinct_player_games, "qualified": qualified,
            "min_rows_required": criteria.min_tier_rows,
            "min_games_required": criteria.min_tier_games,
        }
        if not n:
            row.update(mean_predicted=None, observed_frequency=None, observed_frequency_ci95=None,
                       note="no rows in this tier")
            out.append(row)
            continue
        row["mean_predicted"] = float(p[mask].mean())
        row["observed_frequency"] = float(y[mask].mean())
        row["observed_frequency_ci95"] = _clustered_rate_ci(y[mask], games[mask], reps, seed)
        row["gap"] = row["observed_frequency"] - row["mean_predicted"]
        row["reading"] = (
            "an estimated probability against an observed frequency on this sample; "
            "the estimate is not an established success rate")
        if not qualified:
            row["note"] = ("support below the predeclared minimum; reported as counts, "
                           "not as a rate to rely on")
        out.append(row)
    return out


def _clustered_rate_ci(y: np.ndarray, games: np.ndarray, reps: int, seed: int) -> List[float]:
    clusters: Dict[str, List[int]] = defaultdict(list)
    for idx, game in enumerate(games.tolist()):
        clusters[game].append(idx)
    groups = [np.array(v) for _, v in sorted(clusters.items())]
    if len(groups) < 2:
        return [float("nan"), float("nan")]
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(reps):
        idx = np.concatenate([groups[k] for k in rng.integers(0, len(groups), len(groups))])
        draws.append(float(y[idx].mean()))
    return [float(np.quantile(draws, 0.025)), float(np.quantile(draws, 0.975))]


def under_view(p: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The same rows read as UNDER events.

    An UNDER probability is not a separate estimate, it is 1 - p, and the
    outcome is the complement. Reporting it separately still matters: a model
    can be well calibrated on the OVER side of a lopsided threshold and badly
    calibrated on the side a reader would actually bet.
    """
    return 1.0 - np.asarray(p, dtype=float), 1.0 - np.asarray(y, dtype=float)


# --------------------------------------------------------------------- the freeze


def artifact_hashes(paths: Mapping[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for name, path in sorted(paths.items()):
        with open(path, "rb") as fh:
            out[name] = hashlib.sha256(fh.read()).hexdigest()
    return out


def freeze(*, model_paths: Mapping[str, Any], grids: Mapping[str, Sequence[float]],
           hyperparameters: Mapping[str, Any], rounds: Mapping[str, int],
           calibration: Mapping[str, Any], test_key_digests: Mapping[str, str],
           test_counts: Mapping[str, int], provenance: Mapping[str, Any],
           criteria: Criteria = Criteria()) -> Dict[str, Any]:
    """The evaluation contract, built and hashed before any test outcome is read."""
    document = {
        "version": VERSION,
        "label": LABEL,
        "result_kind": RESULT_KIND,
        "prospective": PROSPECTIVE,
        "frozen_at_stage": "before any test-split outcome is read",
        "selection": {
            "arm": PRIMARY_ARM,
            "calibration_method": CALIBRATION_METHOD,
            "statistics": list(TARGETS),
            "rule": "fixed here; a change after test results invalidates this evaluation",
            "why_this_arm": ("WP-F.2B.1 selected it on validation: it ties or beats the projection "
                             "arm on PTS and AST log loss, carries the lowest uncalibrated ECE on all "
                             "three, trains on 5,812 more player-games and drops the untracked 8C.2 "
                             "out-of-fold dependency"),
            "why_identity_calibration": ("WP-F.2B.2 selected `none` on training out-of-fold rows for this "
                                         "arm on all three statistics; an in-period diagnostic confirmed "
                                         "no monotone map improves log loss"),
        },
        "model_artifacts_sha256": artifact_hashes(model_paths),
        "feature_definitions": {
            "context": list(tp.context_names()),
            "rates": {s: list(tp.rate_names(s)) for s in TARGETS},
            "threshold_columns": {s: list(tp.threshold_names(s, False)) for s in TARGETS},
            "inputs": {s: list(tp.inputs(s, PRIMARY_ARM)) for s in TARGETS},
            "monotone_constraints": {s: list(tp.monotone_constraints(s, PRIMARY_ARM)) for s in TARGETS},
            "banned": sorted(pf.BANNED_FEATURES),
            "forbidden_tokens": sorted(pm.FORBIDDEN_TOKENS),
        },
        "hyperparameters": {s: dict(hyperparameters[s]) for s in TARGETS},
        "rounds": {s: int(rounds[s]) for s in TARGETS},
        "threshold_grids": {s: [float(t) for t in grids[s]] for s in TARGETS},
        "calibration": dict(calibration),
        "eligibility_rules": {
            "source": "player_eligibility via player_baselines.eligible; nothing re-derived here",
            "dnp": ("excluded from the value targets upstream, so a missed game can never enter as a "
                    "nought; threshold_dataset.assert_no_dnp re-checks it"),
            "feature_cutoff": "cutoff <= tip-off, re-checked per row",
            "thresholds": "half-points only, so every row is strictly OVER or UNDER and there is no push",
        },
        "baselines": {
            "normal_l10": "normal tail at the row's own published L10 mean, one dispersion fitted on "
                          "training log loss; exactly monotone",
            "train_rate": "the training OVER rate at each threshold; the marginal, no context",
            "fitted_on": "training split only",
        },
        "reserved_test_split": {
            "keys_sha256": dict(test_key_digests),
            "player_games": dict(test_counts),
            "used_before_now_for": [],
            "rule": "read once, against the criteria in this document",
        },
        "acceptance_criteria": criteria.document(),
        "provenance": dict(provenance),
        "not_validated": (
            "An independent chronological holdout, not a prospective forecast. Nothing here was "
            "issued before a game. A PASS authorises entry into prospective validation only; no "
            "probability may be published or shown as a direction."),
    }
    return document


def freeze_sha256(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def verify_freeze(document: Mapping[str, Any], expected_digest: str,
                  model_paths: Mapping[str, Any]) -> Dict[str, Any]:
    """Refuse to evaluate anything but what was frozen.

    Two separate things are checked, because either alone is defeatable: the
    document still hashes to the digest recorded when it was written, and the
    model files on disk still hash to what the document says they were.
    """
    actual = freeze_sha256(document)
    if actual != expected_digest:
        raise FreezeViolation(
            f"freeze document digest {actual[:12]} does not match the recorded {expected_digest[:12]}; "
            "the evaluation contract has changed since it was frozen")
    recorded = dict(document.get("model_artifacts_sha256") or {})
    now = artifact_hashes(model_paths)
    if set(now) != set(recorded):
        raise FreezeViolation(f"frozen artifacts {sorted(recorded)} but given {sorted(now)}")
    drifted = {k: (recorded[k], now[k]) for k in recorded if recorded[k] != now[k]}
    if drifted:
        raise FreezeViolation(f"model artifacts changed since the freeze: {sorted(drifted)}")
    if document.get("selection", {}).get("arm") != PRIMARY_ARM:
        raise FreezeViolation("the frozen arm is not the primary arm")
    if document.get("selection", {}).get("calibration_method") != CALIBRATION_METHOD:
        raise FreezeViolation("the frozen calibration method is not the selected one")
    return {"freeze_sha256": actual, "artifacts_verified": len(now), "selection_unchanged": True}


def assert_test_identity(document: Mapping[str, Any], stat: str, items: Sequence[pb.Item]) -> None:
    """The test rows now must be the test rows that were reserved."""
    recorded = (document.get("reserved_test_split") or {}).get("keys_sha256", {}).get(stat)
    actual = tp.keys_digest(items)
    if recorded != actual:
        raise FreezeViolation(
            f"{stat}: test split digest {actual[:12]} does not match the reserved {str(recorded)[:12]}; "
            "the held-out population has changed")


def assert_not_prospective(artifact: Mapping[str, Any]) -> None:
    """Refuse an artifact that would pass a replay off as an issued forecast."""
    if artifact.get("prospective") is not False:
        raise ProspectiveMisrepresentation("`prospective` must be exactly False on every F.3 artifact")
    if artifact.get("result_kind") != RESULT_KIND:
        raise ProspectiveMisrepresentation(f"`result_kind` must be {RESULT_KIND!r}")
    for banned in ("issued_at_utc", "issued_before_tipoff", "forecast"):
        if banned in artifact:
            raise ProspectiveMisrepresentation(
                f"{banned!r} implies a record issued before a game; this is a holdout replay")


# --------------------------------------------------------------------- robustness


def slice_definitions() -> Dict[str, Any]:
    """The subgroups, and an honest note on the one that cannot be built."""
    return {
        "available": {
            "home_away": "is_home, a scheduled fact known pregame",
            "playing_time": "minutes_l10_mean bands: <15, 15-24, 24-32, >=32",
            "history_availability": "dnp_last_10_team_games: 0, 1-3, 4+",
            "team_continuity": "team_changed_l10",
            "threshold_band": "low (below the grid median) and high (at or above it)",
        },
        "unavailable": {
            "starter_bench": ("ESPN's starter flag is a post-game box-score field and no pregame "
                              "lineup source is stored, so it is banned upstream in player_baselines. "
                              "Playing-time bands stand in for it and are not the same thing: a "
                              "high-minute bench player and a low-minute starter both exist."),
        },
    }


def row_slices(item: pb.Item, threshold: float, grid_median: float) -> List[str]:
    f = item.sample.features
    minutes = f.get("minutes_l10_mean") or 0.0
    dnps = f.get("dnp_last_10_team_games") or 0.0
    out = [
        "home" if (f.get("is_home") or 0.0) >= 0.5 else "away",
        "minutes_lt_15" if minutes < 15 else
        "minutes_15_24" if minutes < 24 else
        "minutes_24_32" if minutes < 32 else "minutes_ge_32",
        "dnp_l10_none" if dnps == 0 else "dnp_l10_1_3" if dnps <= 3 else "dnp_l10_4_plus",
        "team_changed" if (f.get("team_changed_l10") or 0.0) >= 0.5 else "team_stable",
        "threshold_high" if threshold >= grid_median else "threshold_low",
    ]
    return out


def subgroup_table(rows: tp.Rows, items: Sequence[pb.Item], grid: Sequence[float],
                   challenger: np.ndarray, reference: np.ndarray,
                   criteria: Criteria, bins: int = 10) -> Dict[str, Any]:
    """Per-subgroup log loss for the model and the reference, with counts."""
    grid_median = float(np.median(np.asarray(grid, dtype=float)))
    by_key = {i.key: i for i in items}
    membership: Dict[str, List[int]] = defaultdict(list)
    for idx, (key, threshold) in enumerate(zip(rows.item_keys, rows.thresholds)):
        item = by_key.get(key)
        if item is None:
            continue
        for name in row_slices(item, float(threshold), grid_median):
            membership[name].append(idx)
    out: Dict[str, Any] = {}
    for name, indices in sorted(membership.items()):
        sel = np.array(indices)
        n = len(sel)
        qualified = n >= criteria.min_subgroup_rows
        model_ll = tp.log_loss(rows.y[sel], challenger[sel])
        ref_ll = tp.log_loss(rows.y[sel], reference[sel])
        out[name] = {
            "rows": n, "distinct_games": len(set(np.asarray(rows.game_ids)[sel].tolist())),
            "distinct_player_games": len({rows.item_keys[i] for i in indices}),
            "qualified": qualified, "base_rate": float(rows.y[sel].mean()),
            "log_loss": model_ll, "reference_log_loss": ref_ll,
            "log_loss_minus_reference": model_ll - ref_ll,
            "ece": pb.calibration(rows.y[sel], np.clip(challenger[sel], EPS, 1 - EPS), bins)["ece"],
            "beats_reference": model_ll < ref_ll,
        }
        if not qualified:
            out[name]["note"] = "below the predeclared subgroup minimum; counts only"
    return out


def threshold_coverage(rows: tp.Rows, grid: Sequence[float], criteria: Criteria) -> Dict[str, Any]:
    """Which thresholds the test split actually supports, and which it does not."""
    supported: List[float] = []
    unsupported: List[Dict[str, Any]] = []
    per: Dict[str, Any] = {}
    for threshold in sorted(float(t) for t in grid):
        mask = rows.thresholds == threshold
        n = int(mask.sum())
        base = float(rows.y[mask].mean()) if n else None
        ok = n >= criteria.min_threshold_rows and base is not None and 0.0 < base < 1.0
        per[f"{threshold}"] = {"rows": n, "base_rate": base, "supported": ok,
                               "min_rows_required": criteria.min_threshold_rows}
        if ok:
            supported.append(threshold)
        else:
            unsupported.append({"threshold": threshold, "rows": n, "base_rate": base,
                                "reason": "insufficient test rows" if n < criteria.min_threshold_rows
                                          else "one-sided outcomes"})
    return {
        "grid": [float(t) for t in grid],
        "supported": supported,
        "unsupported": unsupported,
        "per_threshold": per,
        "range": ([min(supported), max(supported)] if supported else None),
        "outside_grid_rule": ("rejected, not extrapolated. The grid comes from training quantiles; a "
                              "threshold beyond it has no fitted support and the model must refuse it "
                              "rather than answer from the edge of its range."),
    }


def servable(coverage: Mapping[str, Any], threshold: float) -> bool:
    """Whether a threshold may be answered at all. The default is no."""
    return float(threshold) in {float(t) for t in coverage.get("supported", ())}


# --------------------------------------------------------------------- the verdict


def verdict(stat: str, *, test_metrics: Mapping[str, Any], validation_log_loss: float,
            comparisons: Mapping[str, Mapping[str, Any]], monotonicity: Mapping[str, Any],
            tiers: Sequence[Mapping[str, Any]], subgroups: Mapping[str, Mapping[str, Any]],
            criteria: Criteria) -> Dict[str, Any]:
    """PASS, FAIL or INCONCLUSIVE for one statistic, against the frozen criteria.

    FAIL is evaluated first and is not overridable by a good number elsewhere:
    a model that breaks its monotone contract or loses to a normal tail has
    not earned a hearing on its tier table.
    """
    fails: List[str] = []
    missing: List[str] = []

    violations = int(monotonicity.get("violations", 0))
    if violations > criteria.max_monotonicity_violations:
        fails.append(f"{violations} monotonicity violations on the test grids")

    ece = test_metrics.get("ece")
    if ece is None or ece > criteria.max_ece:
        fails.append(f"expected calibration error {ece} above {criteria.max_ece}")

    for reference in criteria.must_beat:
        comparison = comparisons.get(reference)
        if comparison is None:
            fails.append(f"no comparison against {reference}")
            continue
        upper = comparison["log_loss_difference_ci95"][1]
        if not upper < 0:
            fails.append(f"does not beat {reference}: log-loss difference CI upper bound {upper:+.5f}")

    test_ll = test_metrics.get("log_loss")
    if test_ll is None:
        fails.append("no test log loss")
    elif validation_log_loss and test_ll > validation_log_loss * (1 + criteria.max_log_loss_degradation):
        fails.append(f"test log loss {test_ll:.5f} exceeds validation {validation_log_loss:.5f} "
                     f"by more than {criteria.max_log_loss_degradation:.0%}")

    qualified_tiers = [t for t in tiers if t.get("qualified")]
    if not qualified_tiers:
        missing.append("no probability tier reached the predeclared support minimum")

    losing = sorted(name for name, row in subgroups.items()
                    if row.get("qualified") and
                    row.get("log_loss_minus_reference", 0.0) > criteria.max_subgroup_reference_loss)
    if losing:
        missing.append(f"qualified subgroups worse than the reference: {', '.join(losing)}")

    if fails:
        decision = "FAIL"
    elif missing:
        decision = "INCONCLUSIVE"
    else:
        decision = "PASS"

    return {
        "statistic": stat,
        "verdict": decision,
        "fail_reasons": fails,
        "shortfalls": missing,
        "qualified_tiers": [t["tier"] for t in qualified_tiers],
        "evidence": {
            "test_log_loss": test_ll, "test_brier": test_metrics.get("brier"), "test_ece": ece,
            "validation_log_loss": validation_log_loss,
            "monotonicity_violations": violations,
            "beats": {r: comparisons[r]["log_loss_difference_ci95"] for r in criteria.must_beat
                      if r in comparisons},
        },
        "authorises": ("entry into prospective validation under prospective_protocol"
                       if decision == "PASS" else "nothing"),
        "does_not_authorise": ["publication", "an Action Pill", "a public probability",
                               "any other statistic"],
    }


def recommendation(verdicts: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """What follows, per statistic. A failure keeps its results and its holdout."""
    by_decision: Dict[str, List[str]] = defaultdict(list)
    for stat, body in verdicts.items():
        by_decision[body["verdict"]].append(stat)
    out: Dict[str, Any] = {"by_verdict": {k: sorted(v) for k, v in sorted(by_decision.items())}}
    if by_decision["FAIL"]:
        out["on_failure"] = {
            "statistics": sorted(by_decision["FAIL"]),
            "action": ("preserve these results unchanged and open a new development cycle with a "
                       "FRESH independent holdout. This test split is now spent for those "
                       "statistics: it has been observed, so re-tuning against it and re-reading it "
                       "would make it a validation split wearing a test split's name."),
        }
    if by_decision["PASS"]:
        out["on_pass"] = {
            "statistics": sorted(by_decision["PASS"]),
            "action": ("eligible to enter prospective validation. Publication remains blocked until a "
                       "prospective window returns GO under prospective_protocol."),
        }
    if by_decision["INCONCLUSIVE"]:
        out["on_inconclusive"] = {
            "statistics": sorted(by_decision["INCONCLUSIVE"]),
            "action": "no release path; the named shortfalls must be closed on data that is not this split",
        }
    out["independence"] = "each statistic stands alone; no verdict transfers to another"
    return out


# --------------------------------------------------------------- serving eligibility


def serving_contract(coverage: Mapping[str, Mapping[str, Any]],
                     verdicts: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """What the model may and may not be asked at serving time."""
    return {
        "supported_thresholds": {s: coverage[s]["supported"] for s in coverage},
        "threshold_range": {s: coverage[s]["range"] for s in coverage},
        "unsupported_threshold_behaviour": {
            "rule": "refuse",
            "detail": ("a threshold outside the frozen grid, or one the holdout does not support, is "
                       "answered with no probability and a stated reason. It is never extrapolated "
                       "from the nearest grid point: the grid's ends are where the training "
                       "quantiles ran out, not where the model's knowledge does."),
            "half_points_only": ("the grid is half-points so every outcome is strictly OVER or UNDER; "
                                 "a whole-number line needs a push rule this model does not have and "
                                 "must be refused"),
        },
        "probability_semantics": {
            "quantity": "P(stat > threshold | the player plays)",
            "conditional_on_playing": True,
            "why": ("training rows come from player_eligibility's value targets, which exclude DNPs. "
                    "The model has never seen a missed game and cannot estimate one."),
            "unconditional_form": ("P(plays) x P(stat > threshold | plays), where P(plays) is the "
                                   "existing 8C.3 participation probability. The two must be combined "
                                   "explicitly; a conditional probability shown as an unconditional "
                                   "one overstates every OVER."),
            "never": "a conditional probability may not be presented as the chance of the event itself",
        },
        "dnp_and_missing_data": {
            "dnp": "excluded upstream; never entered as a zero-stat performance",
            "missing_history": "abstain. A row whose feature window cannot be computed gets no probability",
            "stale_history": "abstain, per the existing pregame fail-closed rules",
            "missing_projection": ("not applicable to the primary arm, which reads no minutes "
                                   "projection; that is part of why it was selected"),
        },
        "point_projections": {
            "may_accompany": True,
            "condition": ("only an independently generated projection, from the frozen 8C.2 conditional "
                          "stat model, and only where it exists for the same player-game"),
            "forbidden": ("deriving a point projection from the threshold probabilities, or deriving a "
                          "probability from a projection. Either would make the two agree by "
                          "construction and destroy the reader's only cross-check."),
            "consistency_not_guaranteed": ("the two models are fitted separately, so a projection may "
                                           "sit on the other side of a line from the probability. That "
                                           "disagreement must be shown, not reconciled silently."),
        },
        "verdict_gate": {s: verdicts[s]["verdict"] for s in verdicts},
        "publication": "blocked for every statistic; prospective validation has not been run",
    }


def population_representativeness(train_span: Mapping[str, Any], test_span: Mapping[str, Any],
                                  coverage: Mapping[str, Any]) -> Dict[str, Any]:
    """Whether the training population resembles future pregame inference."""
    return {
        "training_span": dict(train_span),
        "test_span": dict(test_span),
        "known_differences": [
            ("the holdout is a late-season window; the training split is earlier in the same era, so "
             "neither covers a future season's roster turnover, rule changes or pace shifts"),
            ("eligibility here requires a computable L10 feature window, so early-season players and "
             "returning long-term absences are under-represented relative to a live slate"),
            ("the grid comes from training quantiles, so a player whose role grows beyond that range "
             "is served by refusal rather than by extrapolation"),
        ],
        "threshold_support": {s: len(coverage[s]["supported"]) for s in coverage},
        "verdict": ("partially representative. Adequate for a chronological holdout; NOT a "
                    "substitute for prospective capture, which is the only evidence that a live "
                    "pregame slate resembles the training population."),
    }


# --------------------------------------------------- prospective readiness audit


def prospective_gap() -> Dict[str, Any]:
    """The smallest safe extension that would make threshold probabilities prospective.

    The existing pregame machinery already does the hard parts: it captures
    immutable snapshots at T-90 and T-30, checks that every input timestamp
    precedes record creation and that record creation precedes tip-off,
    verifies frozen model hashes before inference, seals warehouse
    provenance, writes records read-only with their own digests, and scores
    them after a 24 h settle delay. None of that needs rebuilding, and
    rebuilding it would be the unsafe choice.

    What is missing is narrow: the record has nowhere to put a probability
    that belongs to a threshold.
    """
    return {
        "already_in_place": [
            "pregame_snapshots: immutable T-90 / T-30 snapshots with content digests",
            "pregame_inference: frozen-model hash verification before inference",
            "pregame_inference.timing_violations: inputs < record creation < tip-off",
            "pregame_inference.verify_record: record digests and sealed warehouse provenance",
            "prospective_protocol: outcome labelling with a 24 h settle delay, DNP evidence rules, "
            "game-clustered paired bootstrap and the GO / NO_GO / INCONCLUSIVE gate",
            "forecast_quarantine and the fail-closed abstention rules",
        ],
        "smallest_safe_extension": [
            {"change": "a `threshold_probabilities` block inside each player's `predictions`",
             "shape": "stat -> canonical threshold string -> probability, plus model and calibrator ids",
             "why": ("the record currently holds point predictions and participation only, so a "
                     "threshold probability has nowhere to live and would otherwise be recomputed "
                     "after the fact, which is not a pregame record")},
            {"change": "a record schema bump to pregame-prediction-6",
             "why": ("the schema version is what tells a reader which fields a record was allowed to "
                     "have; silently widening v5 would make old and new records indistinguishable")},
            {"change": "the threshold model and calibrator digests added to the frozen-input "
                       "verification already performed before inference",
             "why": "an unpinned model makes every record unreproducible"},
            {"change": "the frozen grid stored in the record, with unsupported thresholds refused",
             "why": "a record must say which thresholds it was willing to answer, or a later reader "
                    "cannot tell refusal from absence"},
            {"change": "outcome labelling extended to the threshold outcome, from the same box score "
                       "the existing labels come from",
             "why": "OVER/UNDER is a deterministic function of an already-labelled final value, so no "
                    "new source and no new dependency is needed"},
            {"change": "a prospective protocol version of its own, with its own window and its own "
                       "predeclared gate",
             "why": ("prospective-protocol-1 freezes the 8C point-prediction endpoints; adding an "
                     "endpoint to a frozen protocol would void it, and its own rules say so")},
        ],
        "explicitly_not_needed": [
            "a new service", "a new dependency", "a new data source",
            "any change to the game-win models", "any frontend change",
            "any change to beta forecast authentication",
        ],
        "blocking_rule": ("no historical holdout prediction may be back-filled into a prospective "
                          "population. The prospective window starts when its protocol hash is "
                          "recorded and scores only games that tip off afterwards."),
    }


# --------------------------------------------------------------------- manifest


def manifest(freeze_document: Mapping[str, Any], freeze_digest: str,
             verification: Mapping[str, Any], targets: Mapping[str, Any],
             verdicts: Mapping[str, Any], serving: Mapping[str, Any],
             readiness: Mapping[str, Any]) -> Dict[str, Any]:
    body = {
        "version": VERSION,
        "label": LABEL,
        "result_kind": RESULT_KIND,
        "prospective": PROSPECTIVE,
        "distinction": (
            "These are independent chronological holdout results. No prediction here was issued "
            "before a game, and none may be described as a forecast that was made."),
        "freeze_sha256": freeze_digest,
        "freeze": dict(freeze_document),
        "freeze_verification": dict(verification),
        "targets": dict(targets),
        "verdicts": dict(verdicts),
        "recommendation": recommendation(verdicts),
        "serving_eligibility": dict(serving),
        "prospective_readiness": dict(readiness),
        "published": False,
        "action_pill_enabled": False,
        "test_split_now_spent": True,
    }
    assert_not_prospective(body)
    return body
