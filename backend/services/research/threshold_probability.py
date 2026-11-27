"""WP-F.2B.1: conditional LightGBM P(stat > threshold) for PTS, REB and AST.

RESEARCH_ONLY and **uncalibrated**. This step estimates a probability; it
does not claim that probability is calibrated, validated or fit to publish.
Calibration is WP-F.2B.2, and `prospective_protocol` decides validation. No
output of this module may reach a public artifact or an Action Pill.

The shape of the problem
-----------------------
WP-F.2A turned the Step 8B samples into (player-game, threshold) -> OVER /
UNDER rows on a 47-point research grid. One model per statistic is fitted to
those rows in long format, with the **threshold as a feature**, so a single
booster answers every threshold instead of 47 unrelated classifiers. That is
what makes the next rule enforceable.

Monotonicity is a constraint, not a hope
----------------------------------------
P(stat > t) must be non-increasing in t for a fixed player-game. A per-
threshold ensemble cannot promise that and will cross itself. Here every
column that varies with the threshold is declared, carries a LightGBM
`monotone_constraints` entry of -1, and is a strictly increasing function of
the threshold at fixed context; every other column is constant in the
threshold. The composite is therefore non-increasing by construction.
`assert_threshold_columns` proves the declaration is complete by perturbing
the threshold and checking which columns move, and `monotonicity_audit`
re-measures the finished model on real grids rather than trusting the flag.

Leakage boundaries, all inherited
---------------------------------
- Samples, eligibility, exclusions, splits and the embargo: `player_baselines`
  on the WP-F.2A warehouse and correction specs. Nothing is re-derived.
- Features: `player_minutes_lgbm.FEATURES`, the approved pregame set, plus
  per-minute rates computed from those same window means.
- Expected minutes: a *projection*, never the target game's minutes.
  Training rows use the Step 8C.2 chronological out-of-fold projections;
  validation rows use the frozen Step 8C.1 booster and the 8C.2 linear blend
  weights, both fitted on the training split only. `assert_inputs_safe`
  refuses anything else.
- The test split is never fitted, tuned, selected on, calibrated against or
  predicted. `forbid_test_rows` raises if a test row reaches a fit.

The 5,812 training rows with no projection
------------------------------------------
Step 8C.2's out-of-fold scheme has a 60-day warm-up, so the first weeks of
history get no projection. That is 5,812 of 32,992 eligible training
player-games, and they are a contiguous calendar block (2024-11-10 to
2024-12-31), not a random sample: the cohort that keeps them is slightly
higher-usage. Substituting the real minutes would be leakage and imputing a
projection would invent one, so neither is done. Instead three arms are
fitted and scored on identical validation rows, which separates the feature
from the sample:

    full_oof_cohort        projections, 27,180 player-games
    no_minutes_oof_cohort  no projections, the same 27,180
    no_minutes_all_train   no projections, all 32,992

Correlated rows
---------------
The 28 PTS rows of one player-game are one observation seen 28 times. They
share a start, so the chronological split never divides them, and every
interval here resamples whole games (which strictly contain player-games)
rather than rows.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import player_participation_lgbm as pp
from backend.services.research import threshold_dataset as td

VERSION = "threshold-probability-f2b1.1"
LABEL = "RESEARCH_ONLY"
CALIBRATED = False
TARGETS = td.TARGETS
PROJECTIONS = ("pred_minutes_lgbm", "pred_minutes_blend")
#: Three fits that isolate the projection feature from the cohort it needs.
ARMS = ("full_oof_cohort", "no_minutes_oof_cohort", "no_minutes_all_train")
#: Simple leakage-safe probability references, fitted on training rows only.
REFERENCES = ("train_rate", "normal_l10")
REFERENCE = "normal_l10"
EPS = 1e-6


def arm_uses_projection(arm: str) -> bool:
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}")
    return arm == "full_oof_cohort"


def arm_cohort(arm: str) -> str:
    """"oof" keeps only rows with an out-of-fold projection; "all" keeps every eligible row."""
    return "all" if arm == "no_minutes_all_train" else "oof"


# --------------------------------------------------------------------------- inputs


def context_names() -> Tuple[str, ...]:
    """The approved pregame context, straight from the 8C.1 input set."""
    return tuple(pm.FEATURES)


def rate_names(stat: str) -> Tuple[str, ...]:
    return tuple(f"{stat}_per_min_l{n}" for n in pf.WINDOWS)


def threshold_names(stat: str, use_projection: bool) -> Tuple[str, ...]:
    """Every column that varies with the threshold. All are constrained -1.

    Each is a strictly increasing function of the threshold at fixed context,
    so a non-increasing constraint on each gives a non-increasing composite.
    """
    names = ["threshold", f"threshold_minus_{stat}_l10_mean"]
    if use_projection:
        names.append(f"threshold_minus_{stat}_rate_l10_x_pred_minutes")
    return tuple(names)


def inputs(stat: str, arm: str) -> Tuple[str, ...]:
    use = arm_uses_projection(arm)
    names = list(context_names()) + list(rate_names(stat))
    if use:
        names += [*PROJECTIONS, f"{stat}_rate_l5_x_pred_minutes", f"{stat}_rate_l10_x_pred_minutes"]
    names += list(threshold_names(stat, use))
    assert_inputs_safe(names, stat)
    return tuple(names)


def monotone_constraints(stat: str, arm: str) -> Tuple[int, ...]:
    """-1 on every threshold column, 0 on everything else."""
    declared = set(threshold_names(stat, arm_uses_projection(arm)))
    return tuple(-1 if n in declared else 0 for n in inputs(stat, arm))


def assert_inputs_safe(names: Sequence[str], stat: str) -> None:
    """Approved pregame features, minutes projections, or declared arithmetic on those."""
    pm.assert_inputs_safe([n for n in names if n in pm.FEATURES])
    allowed = set(pm.FEATURES) | set(PROJECTIONS) | set(rate_names(stat)) | {
        f"{stat}_rate_l5_x_pred_minutes", f"{stat}_rate_l10_x_pred_minutes",
        *threshold_names(stat, True)}
    for n in names:
        if n not in allowed:
            raise pf.LeakageError(f"probability input {n!r} is not approved")
        if n in pf.BANNED_FEATURES or any(t in n for t in pm.FORBIDDEN_TOKENS):
            raise pf.LeakageError(f"probability input {n!r} is not allowed")


# --------------------------------------------------------------------------- rows


@dataclass(frozen=True)
class Config:
    baseline: pb.Config = field(default_factory=pb.Config)
    inner_holdout_days: int = 60
    seed: int = 8031
    learning_rate: float = 0.05
    max_rounds: int = 1500
    early_stopping_rounds: int = 50
    feature_fraction: float = 0.8
    lambda_l2: float = 1.0
    max_bin: int = 255
    #: Deliberately small: a long-format grid is 28x the player-games.
    shapes: Tuple[Tuple[Tuple[str, Any], ...], ...] = tuple(
        (("num_leaves", leaves), ("min_data_in_leaf", leaf_min))
        for leaves in (31, 63) for leaf_min in (400,))
    bootstrap_reps: int = 1000
    calibration_bins: int = 10
    arms: Tuple[str, ...] = ARMS

    def params(self, tuned: Dict[str, Any], constraints: Sequence[int]) -> Dict[str, Any]:
        return {"objective": "binary", "metric": "binary_logloss",
                "learning_rate": self.learning_rate, "feature_fraction": self.feature_fraction,
                "feature_fraction_seed": self.seed, "lambda_l2": self.lambda_l2,
                "max_bin": self.max_bin, "seed": self.seed, "deterministic": True,
                "force_row_wise": True, "num_threads": 1, "verbose": -1,
                "monotone_constraints": list(constraints),
                "monotone_constraints_method": "advanced", **tuned}


def row_context(item: pb.Item, stat: str, extra: Dict[str, Any]) -> Dict[str, float]:
    """Everything about a player-game that does not depend on the threshold."""
    f = item.sample.features
    out: Dict[str, Optional[float]] = {}
    for n in pm.FEATURES:
        if n not in f:
            raise KeyError(f"{item.key}: input {n} not computed")
        out[n] = f[n]
    for n in pf.WINDOWS:
        minutes = f[f"minutes_l{n}_mean"]
        out[f"{stat}_per_min_l{n}"] = (f[f"{stat}_l{n}_mean"] / minutes) if minutes else 0.0
    for p in PROJECTIONS:
        out[p] = extra.get(p)
    projected = extra.get("pred_minutes_lgbm")
    for n in (5, 10):
        out[f"{stat}_rate_l{n}_x_pred_minutes"] = (
            None if projected is None else out[f"{stat}_per_min_l{n}"] * projected)
    return {k: (np.nan if v is None else float(v)) for k, v in out.items()}


def row_threshold(context: Dict[str, float], item: pb.Item, stat: str,
                  threshold: float) -> Dict[str, float]:
    """The threshold columns. Each increases with `threshold`; nothing else here does."""
    l10 = item.sample.features[f"{stat}_l10_mean"]
    out = {"threshold": float(threshold),
           f"threshold_minus_{stat}_l10_mean": float(threshold) - (0.0 if l10 is None else float(l10))}
    projected = context.get(f"{stat}_rate_l10_x_pred_minutes")
    out[f"threshold_minus_{stat}_rate_l10_x_pred_minutes"] = (
        np.nan if projected is None or not np.isfinite(projected) else float(threshold) - projected)
    return out


@dataclass
class Rows:
    """Long-format design matrix plus the grouping every interval must respect."""
    stat: str
    arm: str
    names: Tuple[str, ...]
    X: np.ndarray
    y: np.ndarray
    thresholds: np.ndarray
    item_keys: Tuple[str, ...]          # player-game of each row
    game_ids: Tuple[str, ...]           # game of each row
    starts: Tuple[dt.datetime, ...]

    def __len__(self) -> int:
        return len(self.y)

    @property
    def player_games(self) -> int:
        return len(set(self.item_keys))

    @property
    def games(self) -> int:
        return len(set(self.game_ids))


def build_rows(items: Sequence[pb.Item], stat: str, arm: str, grid: Sequence[float],
               extras: Dict[str, Dict[str, Any]]) -> Rows:
    """One row per (player-game, threshold), labelled by WP-F.2A's own rule."""
    names = inputs(stat, arm)
    td.assert_no_dnp(items, stat)
    td.assert_features_pregame(items)
    X, y, th, keys, games, starts = [], [], [], [], [], []
    for item in items:
        context = row_context(item, stat, extras.get(item.key, {}))
        observed = item.y(stat)
        for threshold in grid:
            cells = {**context, **row_threshold(context, item, stat, threshold)}
            X.append([cells[n] for n in names])
            y.append(1.0 if td.label_outcome(observed, threshold) == td.OVER else 0.0)
            th.append(float(threshold))
            keys.append(item.key)
            games.append(item.sample.game_id)
            starts.append(item.sample.start)
    return Rows(stat, arm, names,
                np.array(X, dtype=float).reshape(len(y), len(names)),
                np.array(y, dtype=float), np.array(th, dtype=float),
                tuple(keys), tuple(games), tuple(starts))


def assert_threshold_columns(stat: str, arm: str, item: pb.Item,
                             extras: Dict[str, Dict[str, Any]],
                             declared: Optional[Sequence[str]] = None) -> None:
    """Prove the declared threshold columns are exactly the ones that move.

    A column that varies with the threshold but carries no constraint would
    silently void the monotonicity guarantee, so the declaration is measured
    rather than asserted in a comment. `declared` defaults to the real
    declaration and exists so a test can hand in an incomplete one and check
    that this guard notices.
    """
    names = inputs(stat, arm)
    declared = set(threshold_names(stat, arm_uses_projection(arm)) if declared is None else declared)
    context = row_context(item, stat, extras.get(item.key, {}))
    low = {**context, **row_threshold(context, item, stat, 0.5)}
    high = {**context, **row_threshold(context, item, stat, 40.5)}
    moved = set()
    for n in names:
        a, b = low[n], high[n]
        if not (np.isnan(a) and np.isnan(b)) and a != b:
            moved.add(n)
            if not b > a:
                raise pf.LeakageError(
                    f"{n!r} is not increasing in the threshold; a -1 constraint would be wrong")
    if moved - declared:
        raise pf.LeakageError(f"undeclared threshold-dependent columns: {sorted(moved - declared)}")
    undeclared_constant = {n for n in declared if n in names and n not in moved
                           and not np.isnan(low[n])}
    if undeclared_constant:
        raise pf.LeakageError(f"declared threshold columns that do not move: {sorted(undeclared_constant)}")


# --------------------------------------------------------------------------- splits


def forbid_test_rows(items: Sequence[pb.Item], config: Config) -> None:
    """The independent test split is never fitted, tuned or selected on."""
    _, validation_end = config.baseline.boundaries
    late = [i.key for i in items if i.sample.start >= validation_end]
    if late:
        raise pf.LeakageError(f"{len(late)} test-split rows reached a fit, e.g. {sorted(late)[:3]}")


def inner_split(train: Sequence[pb.Item], config: Config) -> Dict[str, List[pb.Item]]:
    """A chronological inner holdout at the end of the training split, whole games, embargoed."""
    return pm.inner_split(train, pm.Config(baseline=config.baseline,
                                           inner_holdout_days=config.inner_holdout_days))


# --------------------------------------------------------------------------- model


@dataclass
class ProbabilityModel:
    stat: str
    arm: str
    booster: Any
    names: Tuple[str, ...]
    constraints: Tuple[int, ...]

    def predict(self, rows: Rows) -> np.ndarray:
        if rows.names != self.names:
            raise ValueError("model inputs do not match the rows")
        if tuple(self.booster.feature_name()) != self.names:
            raise ValueError("booster inputs do not match")
        if not len(rows):
            return np.zeros(0)
        return np.clip(self.booster.predict(rows.X, num_threads=1), EPS, 1 - EPS)

    def predict_matrix(self, X: np.ndarray) -> np.ndarray:
        return np.clip(self.booster.predict(X, num_threads=1), EPS, 1 - EPS)

    def to_string(self) -> str:
        return self.booster.model_to_string()

    @classmethod
    def from_string(cls, stat: str, arm: str, text: str) -> "ProbabilityModel":
        booster = pm.require_lightgbm().Booster(model_str=text)
        names = tuple(booster.feature_name())
        assert_inputs_safe(names, stat)
        if names != inputs(stat, arm):
            raise ValueError("stored inputs do not match this arm")
        return cls(stat, arm, booster, names, monotone_constraints(stat, arm))


def fit(rows: Rows, params: Dict[str, Any], rounds: int,
        holdout: Optional[Rows] = None, early_stopping: int = 0) -> Tuple[ProbabilityModel, int]:
    booster, best = pm.train_booster(
        rows.X, rows.y, rows.names, params, rounds,
        None if holdout is None else (holdout.X, holdout.y), early_stopping)
    return ProbabilityModel(rows.stat, rows.arm, booster, rows.names,
                            tuple(params["monotone_constraints"])), best


# --------------------------------------------------------------------------- metrics


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    return pp.log_loss(y, p)


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((np.clip(p, EPS, 1 - EPS) - y) ** 2))


def probability_metrics(y: np.ndarray, p: np.ndarray, bins: int = 10) -> Dict[str, Any]:
    """Log loss, Brier and ECE. ECE is descriptive here: nothing is calibrated yet."""
    if not len(y):
        return {"n": 0, "log_loss": None, "brier": None, "ece": None, "base_rate": None}
    return {"n": int(len(y)), "log_loss": log_loss(y, p), "brier": brier(y, p),
            "ece_uncalibrated": pb.calibration(y, np.clip(p, EPS, 1 - EPS), bins)["ece"],
            "base_rate": float(np.mean(y)), "mean_predicted": float(np.mean(p))}


def by_threshold(rows: Rows, p: np.ndarray, bins: int = 10) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for threshold in sorted(set(rows.thresholds.tolist())):
        mask = rows.thresholds == threshold
        out[f"{threshold}"] = probability_metrics(rows.y[mask], p[mask], bins)
    return out


def clustered_bootstrap(rows: Rows, challenger: np.ndarray, baseline: np.ndarray,
                        reps: int, seed: int) -> Dict[str, Any]:
    """Log-loss and Brier differences, resampling whole games.

    A game is resampled with all of its players and all of their thresholds,
    so neither the 28 rows of one player-game nor the players of one game are
    treated as independent draws.
    """
    clusters: Dict[str, List[int]] = defaultdict(list)
    for idx, game in enumerate(rows.game_ids):
        clusters[game].append(idx)
    groups = [np.array(v) for _, v in sorted(clusters.items())]
    y = rows.y
    ll_c = -(y * np.log(np.clip(challenger, EPS, 1 - EPS))
             + (1 - y) * np.log(np.clip(1 - challenger, EPS, 1 - EPS)))
    ll_b = -(y * np.log(np.clip(baseline, EPS, 1 - EPS))
             + (1 - y) * np.log(np.clip(1 - baseline, EPS, 1 - EPS)))
    br_c, br_b = (challenger - y) ** 2, (baseline - y) ** 2
    rng = np.random.default_rng(seed)
    ll, br = [], []
    for _ in range(reps):
        idx = np.concatenate([groups[k] for k in rng.integers(0, len(groups), len(groups))])
        ll.append(ll_c[idx].mean() - ll_b[idx].mean())
        br.append(br_c[idx].mean() - br_b[idx].mean())
    ll, br = np.array(ll), np.array(br)
    return {"unit": "game", "games": len(groups), "player_games": rows.player_games,
            "rows": len(rows), "reps": reps, "seed": seed,
            "log_loss_difference": float(ll_c.mean() - ll_b.mean()),
            "log_loss_difference_ci95": [float(np.quantile(ll, 0.025)), float(np.quantile(ll, 0.975))],
            "p_challenger_better_log_loss": float(np.mean(ll < 0)),
            "brier_difference": float(br_c.mean() - br_b.mean()),
            "brier_difference_ci95": [float(np.quantile(br, 0.025)), float(np.quantile(br, 0.975))],
            "p_challenger_better_brier": float(np.mean(br < 0))}


# --------------------------------------------------------------------------- monotonicity


def monotonicity_audit(model: ProbabilityModel, items: Sequence[pb.Item], stat: str,
                       grid: Sequence[float], extras: Dict[str, Dict[str, Any]],
                       tolerance: float = 0.0) -> Dict[str, Any]:
    """Measure, per player-game, whether the probability ever rises with the threshold.

    The constraint is declared to LightGBM, but a declaration is not evidence:
    this walks each real grid in order and counts every step that increases.
    """
    if len(grid) < 2:
        return {"player_games": len(items), "steps": 0, "violations": 0,
                "max_increase": 0.0, "violating_player_games": 0, "tolerance": tolerance}
    names = model.names
    steps = violations = bad_items = 0
    worst = 0.0
    for item in items:
        context = row_context(item, stat, extras.get(item.key, {}))
        X = np.array([[{**context, **row_threshold(context, item, stat, t)}[n] for n in names]
                      for t in grid], dtype=float)
        p = model.predict_matrix(X)
        diffs = np.diff(p)
        rises = diffs > tolerance
        steps += len(diffs)
        violations += int(rises.sum())
        if rises.any():
            bad_items += 1
            worst = max(worst, float(diffs.max()))
    return {"player_games": len(items), "grid": list(grid), "steps": steps,
            "violations": violations, "violating_player_games": bad_items,
            "max_increase": worst, "tolerance": tolerance,
            "monotone": violations == 0}


# --------------------------------------------------------------------------- references


def train_rate_reference(train: Rows) -> Dict[float, float]:
    """The training OVER rate at each threshold. No context: the marginal."""
    out: Dict[float, float] = {}
    for threshold in sorted(set(train.thresholds.tolist())):
        mask = train.thresholds == threshold
        out[threshold] = float(np.clip(train.y[mask].mean(), EPS, 1 - EPS)) if mask.any() else 0.5
    return out


def apply_train_rate(rates: Dict[float, float], rows: Rows) -> np.ndarray:
    default = float(np.mean(list(rates.values()))) if rates else 0.5
    return np.array([rates.get(float(t), default) for t in rows.thresholds])


def _normal_tail(mu: np.ndarray, sigma: float, threshold: np.ndarray) -> np.ndarray:
    """P(N(mu, sigma) > threshold) via the error function; monotone in threshold."""
    from math import erf, sqrt
    z = (threshold - mu) / max(sigma, 1e-9)
    vec = np.vectorize(lambda v: 0.5 * (1.0 - erf(v / sqrt(2.0))))
    return np.clip(vec(z), EPS, 1 - EPS)


def fit_normal_reference(train: Rows, l10: np.ndarray) -> Dict[str, Any]:
    """One dispersion parameter, chosen on training rows by log loss.

    The location is the row's own published L10 mean — a pregame value — so
    the reference is leakage-safe and, being a normal tail, is exactly
    monotone in the threshold.
    """
    grid = [round(s, 2) for s in np.arange(1.0, 15.01, 0.25)]
    scored = [(log_loss(train.y, _normal_tail(l10, s, train.thresholds)), s) for s in grid]
    loss, sigma = min(scored)
    return {"sigma": float(sigma), "train_log_loss": float(loss),
            "criterion": "lowest training log loss over sigma in [1, 15] step 0.25",
            "location": "stat_l10_mean"}


def l10_of(rows: Rows, items: Sequence[pb.Item], stat: str) -> np.ndarray:
    lookup = {i.key: i.sample.features[f"{stat}_l10_mean"] for i in items}
    return np.array([0.0 if lookup[k] is None else float(lookup[k]) for k in rows.item_keys])


def apply_normal(reference: Dict[str, Any], rows: Rows, l10: np.ndarray) -> np.ndarray:
    return _normal_tail(l10, reference["sigma"], rows.thresholds)


# --------------------------------------------------------------------------- tuning


def tune(stat: str, arm: str, train: Sequence[pb.Item], grid: Sequence[float],
         extras: Dict[str, Dict[str, Any]], config: Config) -> Dict[str, Any]:
    """Grid and rounds by inner-holdout log loss. Validation is never read here."""
    forbid_test_rows(train, config)
    inner = inner_split(train, config)
    inner_train = build_rows(inner["inner_train"], stat, arm, grid, extras)
    inner_hold = build_rows(inner["inner_holdout"], stat, arm, grid, extras)
    constraints = monotone_constraints(stat, arm)
    trials = []
    for shape in config.shapes:
        tuned = dict(shape)
        model, best = fit(inner_train, config.params(tuned, constraints), config.max_rounds,
                          holdout=inner_hold, early_stopping=config.early_stopping_rounds)
        p = model.predict(inner_hold)
        trials.append({"params": tuned, "best_rounds": best,
                       "inner_holdout": probability_metrics(inner_hold.y, p, config.calibration_bins)})
    if not trials:
        raise ValueError(f"{stat}/{arm}: no grid entries")
    chosen = min(trials, key=lambda t: (t["inner_holdout"]["log_loss"],
                                        json.dumps(t["params"], sort_keys=True)))
    return {"criterion": "lowest inner-holdout log loss",
            "inner": {"inner_train_player_games": inner_train.player_games,
                      "inner_train_rows": len(inner_train),
                      "inner_holdout_player_games": inner_hold.player_games,
                      "inner_holdout_rows": len(inner_hold)},
            "trials": trials, "chosen": chosen}


def manifest(split_counts: Dict[str, Any], provenance: Dict[str, Any],
             test_key_digests: Dict[str, str], config: Config) -> Dict[str, Any]:
    return {
        "version": VERSION,
        "label": LABEL,
        "calibrated": CALIBRATED,
        "not_validated": (
            "Uncalibrated conditional probabilities. No calibration has been fitted, no "
            "accuracy is claimed, and nothing here may be published or shown as a direction."),
        "provenance": provenance,
        "config": json.loads(json.dumps(asdict(config), default=str)),
        "arms": {a: {"uses_minutes_projection": arm_uses_projection(a), "cohort": arm_cohort(a)}
                 for a in ARMS},
        "eligible": split_counts,
        "test_keys_sha256": test_key_digests,
        "test_evaluated": False,
    }


def keys_digest(items: Sequence[pb.Item]) -> str:
    return hashlib.sha256("\n".join(sorted(i.key for i in items)).encode()).hexdigest()
