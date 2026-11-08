"""Step 8B baseline player models. RESEARCH_ONLY and provisional.

Targets: participation (binary), minutes, PTS, REB, AST (regression on
appearances). Every sample, feature and exclusion comes from
`player_eligibility` and `player_features`; nothing here reads a row on its
own, so the D2, Olbrich and provider-inconsistency rules, the cutoff rule
and the banned-field check all apply unchanged.

Sample rules
------------
- Participation: the row is eligible for participation, its L10 window has
  no `feature_history_gap` or `feature_window_unusable`, and the athlete was
  listed in at least one earlier box score. Short history is allowed: the
  frequency baseline smooths it and the logistic model sees the count.
- Value targets: the row is eligible for that target and its L10 window is
  fully valid, which makes the L3 and L5 windows valid too. Every candidate
  for a target is scored on the same samples.

Selection uses the validation split only. The test split's keys are frozen
(digest written) before any model is fitted, and test metrics are computed
once, for the selected baseline, after the selection is recorded.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf

VERSION = "player-baselines-8b.1"
FEATURE_SCHEMA_VERSION = "player-features-1"
LABEL = "RESEARCH_ONLY"
VALUE_TARGETS = ("minutes", "pts", "reb", "ast")
WINDOW_DEFECTS = {pe.FEATURE_HISTORY_GAP, pe.FEATURE_WINDOW_UNUSABLE}
EPS = 1e-6


@dataclass(frozen=True)
class Config:
    train_end: str = "2026-01-01T12:00:00+00:00"
    validation_end: str = "2026-04-13T12:00:00+00:00"
    embargo_days: int = 1
    frequency_alpha: float = 1.0
    logistic_l2: float = 1.0
    logistic_iterations: int = 100
    calibration_bins: int = 10
    low_minutes_threshold: float = 15.0
    early_season_days: int = 30
    min_reliable_subgroup: int = 200

    @property
    def boundaries(self) -> Tuple[dt.datetime, dt.datetime]:
        return pf.parse_time(self.train_end), pf.parse_time(self.validation_end)


@dataclass
class Item:
    sample: pf.Sample
    verdict: pe.RowVerdict

    @property
    def key(self) -> str:
        return f"{self.sample.game_id}:{self.sample.athlete_id}"

    def y(self, target: str) -> float:
        o = self.verdict.observation
        return float(not o.did_not_play) if target == "participation" else float(getattr(o, target))


# --------------------------------------------------------------------------- data


def build_items(verdicts: Sequence[pe.RowVerdict], samples: Sequence[pf.Sample]) -> List[Item]:
    by_key = {(v.observation.game_id, v.observation.athlete_id): v for v in verdicts}
    return [Item(s, by_key[(s.game_id, s.athlete_id)]) for s in samples]


def eligible(item: Item, target: str) -> bool:
    if not item.verdict.eligible(target):
        return False
    if target == "participation":
        return (not set(item.sample.window_reasons[10]) & WINDOW_DEFECTS
                and (item.sample.features["listed_last_10"] or 0) >= 1)
    return item.sample.window_ok(10)


def split(items: Sequence[Item], config: Config) -> Dict[str, List[Item]]:
    train_end, validation_end = config.boundaries
    parts = pf.chronological_split([i.sample for i in items], train_end=train_end,
                                   validation_end=validation_end,
                                   embargo=dt.timedelta(days=config.embargo_days))
    lookup = {(i.sample.game_id, i.sample.athlete_id): i for i in items}
    return {name: [lookup[(s.game_id, s.athlete_id)] for s in samples] for name, samples in parts.items()}


def datasets(parts: Dict[str, List[Item]]) -> Dict[str, Dict[str, List[Item]]]:
    return {t: {name: [i for i in rows if eligible(i, t)] for name, rows in parts.items()}
            for t in ("participation", *VALUE_TARGETS)}


def keys_digest(items: Sequence[Item]) -> str:
    return hashlib.sha256("\n".join(sorted(i.key for i in items)).encode()).hexdigest()


# --------------------------------------------------------------------------- metrics


def regression_metrics(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    err = p - y
    return {"n": int(len(y)), "mae": float(np.mean(np.abs(err))), "rmse": float(np.sqrt(np.mean(err ** 2))),
            "bias": float(np.mean(err))}


def calibration(y: np.ndarray, p: np.ndarray, bins: int) -> Dict[str, Any]:
    edges = np.linspace(0.0, 1.0, bins + 1)
    index = np.clip(np.digitize(p, edges[1:-1], right=False), 0, bins - 1)
    table, ece = [], 0.0
    for b in range(bins):
        mask = index == b
        n = int(mask.sum())
        if n:
            mean_p, mean_y = float(p[mask].mean()), float(y[mask].mean())
            ece += n / len(y) * abs(mean_p - mean_y)
            table.append({"bin": [round(edges[b], 2), round(edges[b + 1], 2)], "n": n,
                          "mean_predicted": mean_p, "observed_rate": mean_y})
    return {"ece": float(ece), "bins": table}


def classification_metrics(y: np.ndarray, p: np.ndarray, bins: int) -> Dict[str, Any]:
    if np.any((p <= 0) | (p >= 1)) or np.any(~np.isfinite(p)):
        raise ValueError("probabilities must lie strictly between 0 and 1")
    q = np.clip(p, EPS, 1 - EPS)
    return {"n": int(len(y)), "base_rate": float(y.mean()), "brier": float(np.mean((p - y) ** 2)),
            "log_loss": float(-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))),
            "calibration": calibration(y, p, bins)}


# --------------------------------------------------------------------------- participation


def frequency(item: Item, alpha: float) -> float:
    f = item.sample.features
    listed, dnp = f["listed_last_10"] or 0.0, f["dnp_last_10_team_games"] or 0.0
    return (listed - dnp + alpha) / (listed + 2 * alpha)


LOGISTIC_INPUTS = ("frequency_l10", "listed_last_10", "minutes_l3_mean", "minutes_l10_mean",
                   "minutes_missing", "rest_days_capped", "rest_missing", "is_home", "playoffs", "play_in",
                   "team_changed_l10", "games_with_team_capped")


def logistic_row(item: Item, alpha: float) -> List[Optional[float]]:
    f = item.sample.features
    rest = f["rest_days"]
    return [frequency(item, alpha), f["listed_last_10"], f["minutes_l3_mean"], f["minutes_l10_mean"],
            float(f["minutes_l10_mean"] is None), None if rest is None else min(rest, 10.0),
            float(rest is None), f["is_home"], float(f["season_type"] == 3), float(f["season_type"] == 5),
            f["team_changed_l10"], min(f["games_with_team"], 20.0)]


@dataclass
class Logistic:
    medians: List[float]
    means: List[float]
    scales: List[float]
    weights: List[float]
    iterations: int
    inputs: Tuple[str, ...] = LOGISTIC_INPUTS

    def matrix(self, rows: Sequence[Sequence[Optional[float]]]) -> np.ndarray:
        X = np.array([[self.medians[j] if v is None else v for j, v in enumerate(r)] for r in rows], dtype=float)
        return (X - np.array(self.means)) / np.array(self.scales)

    def predict(self, rows) -> np.ndarray:
        X = self.matrix(rows)
        z = self.weights[0] + X @ np.array(self.weights[1:])
        return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def fit_logistic(rows: Sequence[Sequence[Optional[float]]], y: np.ndarray, l2: float, iterations: int) -> Logistic:
    """L2-regularised logistic regression by Newton's method: deterministic, no dependencies."""
    raw = np.array([[np.nan if v is None else v for v in r] for r in rows], dtype=float)
    medians = [float(np.nanmedian(raw[:, j])) if np.any(~np.isnan(raw[:, j])) else 0.0 for j in range(raw.shape[1])]
    filled = np.where(np.isnan(raw), np.array(medians), raw)
    means, scales = filled.mean(axis=0), filled.std(axis=0)
    scales[scales == 0] = 1.0
    X = np.hstack([np.ones((len(y), 1)), (filled - means) / scales])
    w = np.zeros(X.shape[1])
    penalty = l2 * np.eye(X.shape[1])
    penalty[0, 0] = 0.0
    used = 0
    for used in range(1, iterations + 1):
        p = 1.0 / (1.0 + np.exp(-np.clip(X @ w, -35, 35)))
        gradient = X.T @ (p - y) + penalty @ w
        hessian = (X * (p * (1 - p))[:, None]).T @ X + penalty
        step = np.linalg.solve(hessian, gradient)
        w -= step
        if np.max(np.abs(step)) < 1e-10:
            break
    return Logistic(medians, means.tolist(), scales.tolist(), w.tolist(), used)


def participation_candidates(train: Sequence[Item], config: Config) -> Dict[str, Callable[[Sequence[Item]], np.ndarray]]:
    rate = float(np.mean([i.y("participation") for i in train]))
    model = fit_logistic([logistic_row(i, config.frequency_alpha) for i in train],
                         np.array([i.y("participation") for i in train]), config.logistic_l2,
                         config.logistic_iterations)
    rate = min(max(rate, EPS), 1 - EPS)
    return {
        "train_rate": lambda items: np.full(len(items), rate),
        "frequency_l10": lambda items: np.array([frequency(i, config.frequency_alpha) for i in items]),
        "logistic": lambda items: model.predict([logistic_row(i, config.frequency_alpha) for i in items]),
    }, model


# --------------------------------------------------------------------------- value targets


def window_mean(item: Item, stat: str, n: int) -> float:
    value = item.sample.features[f"{stat}_l{n}_mean"]
    if value is None:
        raise ValueError(f"{item.key}: {stat}_l{n}_mean missing on a valid window")
    return float(value)


def minutes_candidates() -> Dict[str, Callable[[Item], float]]:
    return {f"minutes_l{n}": (lambda i, n=n: window_mean(i, "minutes", n)) for n in pf.WINDOWS}


def stat_candidates(stat: str, predicted_minutes: Callable[[Item], float]) -> Dict[str, Callable[[Item], float]]:
    """Window averages, and window per-minute rate times predicted minutes.

    Predicted minutes come from the selected minutes baseline, itself built
    only from earlier games; the target game's own minutes are never read.
    """
    out: Dict[str, Callable[[Item], float]] = {f"{stat}_l{n}": (lambda i, n=n: window_mean(i, stat, n))
                                               for n in pf.WINDOWS}
    for n in pf.WINDOWS:
        def rate(i, n=n):
            minutes = window_mean(i, "minutes", n)
            return (window_mean(i, stat, n) / minutes if minutes > 0 else 0.0) * predicted_minutes(i)
        out[f"{stat}_rate_l{n}_x_minutes"] = rate
    return out


# --------------------------------------------------------------------------- subgroups


def season_starts(items: Sequence[Item]) -> Dict[int, dt.datetime]:
    starts: Dict[int, dt.datetime] = {}
    for i in items:
        o = i.verdict.observation
        if o.season_type == 2:
            starts[o.season] = min(starts.get(o.season, i.sample.start), i.sample.start)
    return starts


def subgroups(item: Item, config: Config, starts: Dict[int, dt.datetime]) -> List[str]:
    """Pregame-known groups only. Starter status is not known before tip-off here."""
    f, o = item.sample.features, item.verdict.observation
    groups = ["home" if f["is_home"] else "away"]
    m = f["minutes_l10_mean"]
    if m is not None:
        groups.append("low_minutes_l10" if m < config.low_minutes_threshold else "rotation_minutes_l10")
    start = starts.get(o.season)
    if o.season_type == 2 and start is not None:
        groups.append("early_season" if item.sample.start < start + dt.timedelta(days=config.early_season_days)
                      else "later_season")
    groups.append({2: "regular_season", 3: "playoffs", 5: "play_in"}.get(o.season_type, "other"))
    return groups


def by_subgroup(items: Sequence[Item], y: np.ndarray, p: np.ndarray, metric, config: Config,
                starts) -> Dict[str, Any]:
    groups: Dict[str, List[int]] = {}
    for idx, item in enumerate(items):
        for g in subgroups(item, config, starts):
            groups.setdefault(g, []).append(idx)
    out = {}
    for g, idx in sorted(groups.items()):
        m = metric(y[idx], p[idx])
        m["reliable"] = len(idx) >= config.min_reliable_subgroup
        out[g] = m
    return out


# --------------------------------------------------------------------------- run


@dataclass
class Result:
    split_manifest: Dict[str, Any]
    selection: Dict[str, Any]
    metrics: Dict[str, Any]
    predictions: List[Dict[str, Any]] = field(default_factory=list)
    logistic: Optional[Dict[str, Any]] = None


def run(items: Sequence[Item], config: Config, *, on_frozen: Callable[[Dict[str, Any]], None] = lambda m: None,
        on_selected: Callable[[Dict[str, Any]], None] = lambda s: None) -> Result:
    parts = split(items, config)
    data = datasets(parts)
    starts = season_starts(items)
    manifest = {
        "label": LABEL, "version": VERSION, "feature_schema": FEATURE_SCHEMA_VERSION, "config": asdict(config),
        "splits": {name: {"samples": len(rows), "first": min((i.sample.start for i in rows), default=None),
                          "last": max((i.sample.start for i in rows), default=None),
                          "games": len({i.sample.game_id for i in rows})}
                   for name, rows in parts.items()},
        "eligible": {t: {name: len(rows) for name, rows in d.items()} for t, d in data.items()},
        "test_keys_sha256": {t: keys_digest(d["test"]) for t, d in data.items()},
        "dropped_by_embargo": len(items) - sum(len(r) for r in parts.values()),
    }
    manifest = json.loads(json.dumps(manifest, default=str))
    on_frozen(manifest)                                      # the test set is fixed before any fit

    selection: Dict[str, Any] = {}
    validation_metrics: Dict[str, Any] = {}
    predictions: List[Dict[str, Any]] = []

    # A. participation -------------------------------------------------------
    d = data["participation"]
    candidates, model = participation_candidates(d["train"], config)
    yv = np.array([i.y("participation") for i in d["validation"]])
    scored = {name: classification_metrics(yv, fn(d["validation"]), config.calibration_bins)
              for name, fn in candidates.items()}
    validation_metrics["participation"] = scored
    selection["participation"] = min(scored, key=lambda n: (scored[n]["log_loss"], n))

    # B. minutes, then C. stats using the selected minutes baseline ----------
    def score_values(target, cands, rows):
        y = np.array([i.y(target) for i in rows])
        return {name: regression_metrics(y, np.array([fn(i) for i in rows])) for name, fn in cands.items()}

    mins = minutes_candidates()
    validation_metrics["minutes"] = score_values("minutes", mins, data["minutes"]["validation"])
    selection["minutes"] = min(validation_metrics["minutes"], key=lambda n: (validation_metrics["minutes"][n]["mae"], n))
    predicted_minutes = mins[selection["minutes"]]
    stat_cands = {s: stat_candidates(s, predicted_minutes) for s in ("pts", "reb", "ast")}
    for s, cands in stat_cands.items():
        validation_metrics[s] = score_values(s, cands, data[s]["validation"])
        selection[s] = min(validation_metrics[s], key=lambda n: (validation_metrics[s][n]["mae"], n))
    selection = {"label": LABEL, "selected_on": "validation", "criteria": {
        "participation": "lowest log loss", "minutes": "lowest MAE", "pts": "lowest MAE",
        "reb": "lowest MAE", "ast": "lowest MAE"}, "selected": selection}
    on_selected(selection)                                   # recorded before the test set is read

    # Frozen test: the selected baseline only. Logistic and the train rate are
    # refitted on train + validation, as they would be for a final model.
    test_metrics: Dict[str, Any] = {}
    chosen = selection["selected"]
    refit, refit_model = participation_candidates(d["train"] + d["validation"], config)
    for target in ("participation", *VALUE_TARGETS):
        rows = data[target]["test"]
        if keys_digest(rows) != manifest["test_keys_sha256"][target]:
            raise AssertionError(f"{target}: test set changed after it was frozen")
        y = np.array([i.y(target) for i in rows])
        if target == "participation":
            p = refit[chosen[target]](rows)
            test_metrics[target] = {chosen[target]: classification_metrics(y, p, config.calibration_bins)}
            sub = lambda yy, pp: classification_metrics(yy, pp, config.calibration_bins) | {"calibration": None}
        else:
            fn = (mins if target == "minutes" else stat_cands[target])[chosen[target]]
            p = np.array([fn(i) for i in rows])
            test_metrics[target] = {chosen[target]: regression_metrics(y, p)}
            sub = regression_metrics
        test_metrics[target][chosen[target]]["subgroups"] = by_subgroup(rows, y, p, sub, config, starts)
        for i, yy, pp in zip(rows, y, p):
            predictions.append({"split": "test", "target": target, "key": i.key,
                                "start": i.sample.start.isoformat(), "y": yy, chosen[target]: float(pp)})

    # Validation predictions for every candidate, and validation subgroups for the selected.
    val_subgroups = {}
    for target in ("participation", *VALUE_TARGETS):
        rows = data[target]["validation"]
        y = np.array([i.y(target) for i in rows])
        if target == "participation":
            preds = {n: fn(rows) for n, fn in candidates.items()}
            sub = lambda yy, pp: classification_metrics(yy, pp, config.calibration_bins) | {"calibration": None}
        else:
            cands = mins if target == "minutes" else stat_cands[target]
            preds = {n: np.array([fn(i) for i in rows]) for n, fn in cands.items()}
            sub = regression_metrics
        val_subgroups[target] = by_subgroup(rows, y, preds[chosen[target]], sub, config, starts)
        for idx, i in enumerate(rows):
            predictions.append({"split": "validation", "target": target, "key": i.key,
                                "start": i.sample.start.isoformat(), "y": float(y[idx]),
                                **{n: float(v[idx]) for n, v in preds.items()}})

    metrics = {"label": LABEL, "provisional": True, "validation": validation_metrics,
               "validation_subgroups_selected": val_subgroups, "test_selected_only": test_metrics,
               "subgroups_unavailable": {"starter_bench": "ESPN's starter flag is a post-game box-score "
                                         "field; no pregame lineup source is stored, so it is banned."}}
    logistic = {"train": asdict(model), "train_plus_validation": asdict(refit_model)}
    return Result(manifest, selection, metrics, predictions, logistic)
