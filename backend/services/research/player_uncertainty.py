"""Step 8D.2: predictive uncertainty and calibration research. RESEARCH_ONLY, development data only.

Everything here runs on the training and validation splits. The frozen test split
(spent by Step 8D.1) is refused by every entry point: any row starting at or after
`validation_end` raises LeakageError.

Nothing here changes an evaluated model. The frozen 8B/8C models are only *read*
and scored; every new object (quantile models, refit point models, residual
offsets, recalibration maps) is a new research candidate.

Chronology
----------
- Training split (< train_end) is cut by `pm.inner_split` into inner_train and the
  last 60 days, inner_holdout ("training-derived calibration fold").
- Validation split (train_end .. validation_end) is cut at `VALIDATION_CUT` into
  val_early (calibration) and val_late (evaluation), with a 1-day embargo.
  Every calibration object is fitted on data strictly earlier than the rows it is
  evaluated on.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import player_pipeline_readiness as pr
from backend.services.research import player_stats_lgbm as ps

VERSION = "player-uncertainty-8d2.1"
LABEL = pb.LABEL
LEVELS = (0.5, 0.8, 0.9)
QUANTILES = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
#: Fixed before any 8D.2 result was computed: roughly the middle of the validation window.
VALIDATION_CUT = "2026-02-20T12:00:00+00:00"
EMBARGO = dt.timedelta(days=1)
RELIABLE_MIN_N = 200


class LeakageError(pr.LeakageError):
    pass


# --------------------------------------------------------------------------- temporal isolation


def assert_development(items: Sequence[pb.Item], config: pb.Config) -> None:
    """Refuse any row of the spent frozen test split (start >= validation_end)."""
    end = config.boundaries[1]
    late = [i.key for i in items if i.sample.start >= end]
    if late:
        raise LeakageError(f"{len(late)} rows at or after validation_end (frozen test, spent): {late[:3]}")


def assert_before(fit_rows: Sequence[pb.Item], eval_rows: Sequence[pb.Item], what: str) -> None:
    """Every row used to fit `what` starts strictly before every row it is evaluated on."""
    if fit_rows and eval_rows:
        last, first = max(i.sample.start for i in fit_rows), min(i.sample.start for i in eval_rows)
        if last >= first:
            raise LeakageError(f"{what}: fit rows reach {last.isoformat()}, evaluation starts {first.isoformat()}")
    overlap = {i.key for i in fit_rows} & {i.key for i in eval_rows}
    if overlap:
        raise LeakageError(f"{what}: {len(overlap)} rows are in both the fit and evaluation sets")


def validation_halves(rows: Sequence[pb.Item], config: pb.Config,
                      cut_at: str = VALIDATION_CUT) -> Dict[str, List[pb.Item]]:
    assert_development(rows, config)
    train_end, _ = config.boundaries
    if any(i.sample.start < train_end for i in rows):
        raise LeakageError("validation_halves takes validation rows only")
    cut = dt.datetime.fromisoformat(cut_at)
    return {"val_early": [i for i in rows if i.sample.start < cut - EMBARGO],
            "val_late": [i for i in rows if i.sample.start >= cut]}


# --------------------------------------------------------------------------- interval arithmetic


def conformal_quantile(scores: np.ndarray, level: float) -> float:
    """Split-conformal quantile: the ceil((n+1)·level)-th smallest score (inf if that exceeds n)."""
    s = np.sort(np.asarray(scores, dtype=float))
    n = len(s)
    if n == 0:
        raise ValueError("no calibration scores")
    k = math.ceil((n + 1) * level)
    return float("inf") if k > n else float(s[k - 1])


def coverage(y: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> Dict[str, Any]:
    y, lo, hi = (np.asarray(a, dtype=float) for a in (y, lo, hi))
    if np.any(lo > hi):
        raise ValueError("interval lower bound above upper bound")
    inside = (y >= lo) & (y <= hi)
    w = hi - lo
    return {"n": int(len(y)), "coverage": float(inside.mean()) if len(y) else float("nan"),
            "below": float((y < lo).mean()) if len(y) else float("nan"),
            "above": float((y > hi).mean()) if len(y) else float("nan"),
            "mean_width": float(w.mean()) if len(y) else float("nan"),
            "median_width": float(np.median(w)) if len(y) else float("nan")}


def coverage_ci(items: Sequence[pb.Item], y, lo, hi, reps: int, seed: int) -> List[float]:
    """Game-clustered bootstrap 95% interval for coverage."""
    inside = ((np.asarray(y) >= lo) & (np.asarray(y) <= hi)).astype(float)
    games: Dict[str, List[int]] = {}
    for k, i in enumerate(items):
        games.setdefault(i.sample.game_id, []).append(k)
    clusters = [np.array(v) for _, v in sorted(games.items())]
    rng = np.random.default_rng(seed)
    draws = [inside[np.concatenate([clusters[j] for j in rng.integers(0, len(clusters), len(clusters))])].mean()
             for _ in range(reps)]
    return [float(np.quantile(draws, 0.025)), float(np.quantile(draws, 0.975))]


def residual_offsets(resid: np.ndarray, level: float) -> Tuple[float, float]:
    """Asymmetric empirical-residual interval: conformal lower/upper residual quantiles."""
    a = (1 - level) / 2
    lo = -conformal_quantile(-np.asarray(resid), 1 - a)     # conservative lower quantile
    hi = conformal_quantile(resid, 1 - a)
    return lo, hi


def absolute_offset(resid: np.ndarray, level: float) -> float:
    return conformal_quantile(np.abs(resid), level)


def cqr_offset(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, level: float) -> float:
    """Conformalised quantile regression (Romano et al. 2019) widening term."""
    return conformal_quantile(np.maximum(lo - y, y - hi), level)


def sort_quantiles(q: np.ndarray) -> np.ndarray:
    """Fix quantile crossing by sorting each row (rearrangement)."""
    return np.sort(q, axis=1)


def quantile_columns(level: float) -> Tuple[float, float]:
    a = round((1 - level) / 2, 4)
    return a, round(1 - a, 4)


# --------------------------------------------------------------------------- research candidate models


def stat_names(stat: str) -> Tuple[str, ...]:
    return pm.FEATURES if stat == "minutes" else ps.inputs(stat, "full")


def stat_X(stat: str, rows: Sequence[pb.Item], extras) -> np.ndarray:
    return pm.matrix(rows) if stat == "minutes" else ps.stat_matrix(rows, stat, extras, stat_names(stat))


def fit_candidate(stat: str, rows: Sequence[pb.Item], extras, params: Dict[str, Any], rounds: int,
                  objective: Dict[str, Any], config: pb.Config):
    """A new research model on development rows (never the frozen evaluated files)."""
    assert_development(rows, config)
    train_end, _ = config.boundaries
    if any(i.sample.start >= train_end for i in rows):
        raise LeakageError("research candidates are fitted on training rows only")
    p = {**params, **objective, "metric": "None"}
    y = np.array([i.y(stat) for i in rows])
    booster, _ = pm.train_booster(stat_X(stat, rows, extras), y, stat_names(stat), p, rounds)
    return booster


def predict(booster, stat: str, rows: Sequence[pb.Item], extras) -> np.ndarray:
    if not rows:
        return np.zeros(0)
    return booster.predict(stat_X(stat, rows, extras), num_threads=1)


# --------------------------------------------------------------------------- calibration maps


def pav(x: np.ndarray, y: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Isotonic (non-decreasing) regression by pool-adjacent-violators; returns knots (x, fitted)."""
    o = np.argsort(x, kind="stable")
    xs, ys = np.asarray(x, float)[o], np.asarray(y, float)[o]
    blocks: List[List[float]] = []          # [sum_y, count, x_max]
    for xi, yi in zip(xs, ys):
        blocks.append([yi, 1.0, xi])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            s, c, xm = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += c
            blocks[-1][2] = xm
    return np.array([b[2] for b in blocks]), np.array([b[0] / b[1] for b in blocks])


def apply_isotonic(knots: Tuple[np.ndarray, np.ndarray], p: np.ndarray) -> np.ndarray:
    kx, ky = knots
    return np.interp(p, kx, ky)


def fit_linear(p: np.ndarray, y: np.ndarray) -> Tuple[float, float]:
    b, a = np.polyfit(p, y, 1)
    return float(a), float(b)


def decile_gap(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    cal = pr.regression_calibration(y, p)
    mean = float(np.mean(y))
    return {"max_decile_abs_gap": cal["max_decile_abs_gap"], "mean_observed": mean,
            "ratio": cal["max_decile_abs_gap"] / mean if mean else float("nan"),
            "ols_slope": cal["ols_slope_observed_on_predicted"], "deciles": cal["deciles"]}


def logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def fit_platt(p: np.ndarray, y: np.ndarray, iters: int = 50) -> Tuple[float, float]:
    """1-D logistic regression of y on logit(p) by Newton's method (deterministic)."""
    z = logit(p)
    a, b = 0.0, 1.0
    for _ in range(iters):
        q = 1 / (1 + np.exp(-(a + b * z)))
        w = q * (1 - q) + 1e-12
        g = np.array([np.sum(q - y), np.sum((q - y) * z)])
        h = np.array([[w.sum(), (w * z).sum()], [(w * z).sum(), (w * z * z).sum()]])
        step = np.linalg.solve(h, g)
        a, b = a - step[0], b - step[1]
        if np.abs(step).max() < 1e-10:
            break
    return float(a), float(b)


def apply_platt(ab: Tuple[float, float], p: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-(ab[0] + ab[1] * logit(p))))
