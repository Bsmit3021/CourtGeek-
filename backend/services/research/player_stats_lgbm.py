"""Step 8C.2: LightGBM PTS, REB and AST challengers. RESEARCH_ONLY and provisional.

Three independent regressors, one per statistic, for players who appear (the
Step 8B value targets), on the Step 8B samples, splits and frozen test keys.

Leakage-safe expected minutes
-----------------------------
A stat model may read a minutes *projection*, never the target game's minutes.
- Training rows get chronological out-of-fold projections: the training split
  is cut into calendar-month folds; a fold's rows are projected by a minutes
  model fitted only on minutes-eligible rows that started at least
  `embargo_days` before the fold began. Rows in the first `min_history_days`
  have no earlier data, get no projection and are not used to train.
- Validation rows are projected by minutes models fitted on the whole
  training split: the Step 8C.1 LightGBM model (refitted, and checked against
  the 8C.1 artifact by the script) and a linear L3/L5/L10 blend.
- The test split is never projected, predicted or scored.

Tuning uses an inner holdout carved from the end of the training split, as in
Step 8C.1. Validation is scored once per model, and no choice between models
is made on the test split.

Two loss families are kept apart, because they estimate different things:
L1 (absolute error) predicts a conditional median and is tuned by MAE; L2
(squared error) predicts a conditional mean and is tuned by RMSE. Each family
has three input sets (full, no minutes projection, no opponent context), each
tuned the same way, so every ablation compares like with like.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import opponent_features as of
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm

VERSION = "player-stats-lgbm-8c2.1"
LABEL = pb.LABEL
TARGETS = ("pts", "reb", "ast")
PROJECTIONS = ("pred_minutes_lgbm", "pred_minutes_blend")
#: loss -> (LightGBM objective, inner-holdout tuning metric)
LOSSES = {"l1": ("regression_l1", "mae"), "l2": ("regression", "rmse")}
INPUT_SETS = ("full", "no_minutes_projection", "no_opponent")
VARIANTS = tuple(f"{loss}_{inp}" for loss in LOSSES for inp in INPUT_SETS)


def parse_variant(variant: str) -> Tuple[str, str]:
    loss, _, inp = variant.partition("_")
    if loss not in LOSSES or inp not in INPUT_SETS:
        raise ValueError(f"unknown variant {variant!r}")
    return loss, inp
_DERIVED = re.compile(r"^(?:pts|reb|ast)_(?:per_min_l(?:3|5|10)|rate_l(?:5|10)_x_pred_minutes)$")


def derived_names(stat: str) -> Tuple[str, ...]:
    return (*(f"{stat}_per_min_l{n}" for n in pf.WINDOWS), f"{stat}_rate_l5_x_pred_minutes",
            f"{stat}_rate_l10_x_pred_minutes")


def inputs(stat: str, input_set: str) -> Tuple[str, ...]:
    if input_set not in INPUT_SETS:
        raise ValueError(f"unknown input set {input_set!r}")
    names = list(pm.FEATURES) + [f"{stat}_per_min_l{n}" for n in pf.WINDOWS]
    if input_set != "no_minutes_projection":
        names += [*PROJECTIONS, f"{stat}_rate_l5_x_pred_minutes", f"{stat}_rate_l10_x_pred_minutes"]
    if input_set != "no_opponent":
        names += list(of.FEATURES)
    assert_inputs_safe(names)
    return tuple(names)


def assert_inputs_safe(names: Sequence[str]) -> None:
    """Approved pregame features, verified opponent context, projections, or arithmetic on those."""
    base = [n for n in names if n in pm.FEATURES]
    pm.assert_inputs_safe(base)
    of.assert_names_safe([n for n in names if n in of.FEATURES])
    for n in names:
        if n in pm.FEATURES or n in of.FEATURES or n in PROJECTIONS or _DERIVED.match(n):
            if n in pf.BANNED_FEATURES or any(t in n for t in pm.FORBIDDEN_TOKENS):
                raise pf.LeakageError(f"stat input {n!r} is not allowed")
            continue
        raise pf.LeakageError(f"stat input {n!r} is not approved")


@dataclass(frozen=True)
class Config:
    minutes: pm.Config = field(default_factory=pm.Config)
    min_history_days: int = 60
    #: Tree shapes searched for every variant; the objective comes from the loss.
    shapes: Tuple[Tuple[Tuple[str, Any], ...], ...] = tuple(
        (("num_leaves", leaves), ("min_data_in_leaf", leaf_min)) for leaves in (15, 31) for leaf_min in (100, 400))
    variants: Tuple[str, ...] = VARIANTS

    @property
    def baseline(self) -> pb.Config:
        return self.minutes.baseline


# --------------------------------------------------------------------------- minutes projections


def blend_rows(items: Sequence[pb.Item], stat: str = "minutes") -> np.ndarray:
    return np.array([[1.0, *(pb.window_mean(i, stat, n) for n in pf.WINDOWS)] for i in items]).reshape(-1, 4)


def fit_blend(items: Sequence[pb.Item], stat: str = "minutes") -> List[float]:
    """Ordinary least squares on [1, L3, L5, L10] of `stat`, from the items' own labels."""
    if not items:
        raise ValueError("cannot fit a blend on no rows")
    w, *_ = np.linalg.lstsq(blend_rows(items, stat), np.array([i.y(stat) for i in items]), rcond=None)
    return [float(x) for x in w]


def apply_blend(weights: Sequence[float], items: Sequence[pb.Item], stat: str = "minutes") -> np.ndarray:
    if not items:
        return np.zeros(0)
    return blend_rows(items, stat) @ np.array(weights)


def month_start(t: dt.datetime) -> dt.datetime:
    return dt.datetime(t.year, t.month, 1, tzinfo=dt.timezone.utc)


def next_month(t: dt.datetime) -> dt.datetime:
    return dt.datetime(t.year + (t.month == 12), t.month % 12 + 1, 1, tzinfo=dt.timezone.utc)


def oof_projections(minutes_train: Sequence[pb.Item], targets: Sequence[pb.Item], params: Dict[str, Any],
                    rounds: int, config: Config) -> Tuple[Dict[str, Dict[str, float]], List[Dict[str, Any]]]:
    """Chronological out-of-fold minutes projections for `targets` (training rows only)."""
    train_end, _ = config.baseline.boundaries
    if any(i.sample.start >= train_end for i in (*minutes_train, *targets)):
        raise pf.LeakageError("out-of-fold projections are for training rows only")
    if not targets:
        return {}, []
    embargo = dt.timedelta(days=config.baseline.embargo_days)
    first = min(i.sample.start for i in minutes_train) if minutes_train else min(i.sample.start for i in targets)
    fold = month_start(first + dt.timedelta(days=config.min_history_days))
    out: Dict[str, Dict[str, float]] = {}
    folds = []
    last = max(i.sample.start for i in targets)
    while fold <= last:
        end = next_month(fold)
        rows = [i for i in targets if fold <= i.sample.start < end]
        fit_rows = [i for i in minutes_train if i.sample.start < fold - embargo]
        if rows and fit_rows:
            model, _ = pm.fit(fit_rows, params, rounds)
            weights = fit_blend(fit_rows)
            lgbm, blend = model.predict(rows), apply_blend(weights, rows)
            for i, a, b in zip(rows, lgbm, blend):
                out[i.key] = {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b), "fold": fold.isoformat()}
            folds.append({"fold": fold.isoformat(), "fit_rows": len(fit_rows),
                          "fit_last_start": max(i.sample.start for i in fit_rows).isoformat(),
                          "projected_rows": len(rows), "blend_weights": weights})
        fold = end
    return out, folds


# --------------------------------------------------------------------------- stat inputs


def row_values(item: pb.Item, stat: str, extra: Dict[str, Any], names: Sequence[str]) -> List[float]:
    f = item.sample.features
    values: Dict[str, Optional[float]] = {}
    for n in pf.WINDOWS:
        minutes = f[f"minutes_l{n}_mean"]
        values[f"{stat}_per_min_l{n}"] = (f[f"{stat}_l{n}_mean"] / minutes) if minutes else 0.0
    for p in PROJECTIONS:
        values[p] = extra.get(p)
    for n in (5, 10):
        projected = extra.get("pred_minutes_lgbm")
        values[f"{stat}_rate_l{n}_x_pred_minutes"] = (None if projected is None
                                                      else values[f"{stat}_per_min_l{n}"] * projected)
    for name in of.FEATURES:
        values[name] = extra.get(name)
    out = []
    for name in names:
        if name in pm.FEATURES:
            if name not in f:
                raise KeyError(f"{item.key}: input {name} not computed")
            v = f[name]
        else:
            v = values[name]
        out.append(np.nan if v is None else float(v))
    return out


def stat_matrix(items: Sequence[pb.Item], stat: str, extras: Dict[str, Dict[str, Any]],
                names: Sequence[str]) -> np.ndarray:
    return np.array([row_values(i, stat, extras.get(i.key, {}), names) for i in items],
                    dtype=float).reshape(len(items), len(names))


@dataclass
class StatModel:
    stat: str
    variant: str
    booster: Any
    names: Tuple[str, ...]

    def predict(self, items: Sequence[pb.Item], extras: Dict[str, Dict[str, Any]]) -> np.ndarray:
        if tuple(self.booster.feature_name()) != self.names:
            raise ValueError("model inputs do not match")
        if not items:
            return np.zeros(0)
        return np.clip(self.booster.predict(stat_matrix(items, self.stat, extras, self.names), num_threads=1),
                       0.0, None)

    @classmethod
    def from_string(cls, stat: str, variant: str, text: str) -> "StatModel":
        booster = pm.require_lightgbm().Booster(model_str=text)
        names = tuple(booster.feature_name())
        assert_inputs_safe(names)
        return cls(stat, variant, booster, names)


def fit_stat(stat: str, variant: str, rows: Sequence[pb.Item], extras, params: Dict[str, Any], rounds: int,
             holdout: Optional[Sequence[pb.Item]] = None, early_stopping: int = 0) -> Tuple[StatModel, int]:
    names = inputs(stat, parse_variant(variant)[1])
    y = np.array([i.y(stat) for i in rows])
    hold = None if holdout is None else (stat_matrix(holdout, stat, extras, names),
                                         np.array([i.y(stat) for i in holdout]))
    booster, best = pm.train_booster(stat_matrix(rows, stat, extras, names), y, names, params, rounds, hold,
                                     early_stopping)
    return StatModel(stat, variant, booster, names), best


def tune_stat(stat: str, variant: str, rows: Sequence[pb.Item], extras, config: Config) -> Dict[str, Any]:
    inner = pm.inner_split(rows, config.minutes)
    y = np.array([i.y(stat) for i in inner["inner_holdout"]])
    objective, metric = LOSSES[parse_variant(variant)[0]]
    grid = [{"objective": objective, **dict(shape)} for shape in config.shapes]
    if not grid:
        raise ValueError(f"{variant}: no grid entries")
    trials = []
    for tuned in grid:
        model, best = fit_stat(stat, variant, inner["inner_train"], extras, config.minutes.params(tuned),
                               config.minutes.max_rounds, inner["inner_holdout"], config.minutes.early_stopping_rounds)
        trials.append({"params": tuned, "best_rounds": best,
                       "inner_holdout": pb.regression_metrics(y, model.predict(inner["inner_holdout"], extras))})
    chosen = min(trials, key=lambda t: (t["inner_holdout"][metric], json.dumps(t["params"], sort_keys=True)))
    return {"criterion": f"lowest inner-holdout {metric.upper()}", "inner_samples": {k: len(v) for k, v in inner.items()},
            "trials": trials, "chosen": chosen}


# --------------------------------------------------------------------------- baselines


def baselines(stat: str, rows: Sequence[pb.Item], extras, blend_weights: Sequence[float]) -> Dict[str, np.ndarray]:
    out = {name: np.array([fn(i) for i in rows]) for name, fn in
           pb.stat_candidates(stat, pb.minutes_candidates()["minutes_l5"]).items()}   # 8B set, x L5 minutes
    for proj in PROJECTIONS:
        p = np.array([extras[i.key][proj] for i in rows])
        for n in pf.WINDOWS:
            rate = np.array([(pb.window_mean(i, stat, n) / m) if (m := pb.window_mean(i, "minutes", n)) > 0 else 0.0
                             for i in rows])
            out[f"{stat}_rate_l{n}_x_{proj}"] = rate * p
    out[f"{stat}_linear_blend"] = apply_blend(blend_weights, rows, stat)
    return out


# --------------------------------------------------------------------------- run


@dataclass
class Result:
    split_manifest: Dict[str, Any]
    minutes: Dict[str, Any]
    minutes_model: pm.MinutesModel
    oof: Dict[str, Dict[str, float]]
    folds: List[Dict[str, Any]]
    targets: Dict[str, Dict[str, Any]]
    models: Dict[Tuple[str, str], StatModel]
    predictions: List[Dict[str, Any]]


def union(*groups: Sequence[pb.Item]) -> List[pb.Item]:
    seen: Dict[str, pb.Item] = {}
    for rows in groups:
        for i in rows:
            seen.setdefault(i.key, i)
    return sorted(seen.values(), key=lambda i: (i.sample.start, i.key))


def run(items: Sequence[pb.Item], opponent: Tuple[Dict, Dict], config: Config, *,
        on_frozen: Callable[[Dict[str, Any]], None] = lambda m: None) -> Result:
    pm.require_lightgbm()
    parts = pb.split(items, config.baseline)
    data = pb.datasets(parts)
    starts = pb.season_starts(items)
    manifest = json.loads(json.dumps({
        "label": LABEL, "version": VERSION, "baseline_config": asdict(config.baseline),
        "eligible": {t: {n: len(r) for n, r in data[t].items()} for t in ("minutes", *TARGETS)},
        "test_keys_sha256": {t: pb.keys_digest(data[t]["test"]) for t in ("minutes", *TARGETS)},
        "test_evaluated": False,
    }, default=str))
    on_frozen(manifest)                                   # the test set is fixed, and never read below

    # 1. Minutes: the 8C.1 model on the whole training split, its OOF twin, and the linear blend.
    minutes_result = pm.run(items, config.minutes)
    mparams, mrounds = minutes_result.params, minutes_result.metrics["training"]["rounds"]
    train_rows = union(data["minutes"]["train"], *(data[s]["train"] for s in TARGETS))
    val_rows = union(data["minutes"]["validation"], *(data[s]["validation"] for s in TARGETS))
    oof, folds = oof_projections(data["minutes"]["train"], train_rows, mparams, mrounds, config)
    blend_weights = fit_blend(data["minutes"]["train"])
    val_lgbm, val_blend = minutes_result.model.predict(val_rows), apply_blend(blend_weights, val_rows)
    extras: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in oof.items()}
    for i, a, b in zip(val_rows, val_lgbm, val_blend):
        extras[i.key] = {"pred_minutes_lgbm": float(a), "pred_minutes_blend": float(b)}
    opp = of.context(union(train_rows, val_rows), *opponent)
    for k, v in opp.items():
        extras.setdefault(k, {}).update(v)

    minutes_report = minutes_comparison(data["minutes"], extras, blend_weights, mparams, mrounds, config, starts)

    # 2. One model per statistic and variant.
    targets: Dict[str, Dict[str, Any]] = {}
    models: Dict[Tuple[str, str], StatModel] = {}
    predictions: List[Dict[str, Any]] = []
    for stat in TARGETS:
        rows = [i for i in data[stat]["train"] if i.key in oof]
        vrows = data[stat]["validation"]
        y = np.array([i.y(stat) for i in vrows])
        preds = baselines(stat, vrows, extras, fit_blend(data[stat]["train"], stat))
        report: Dict[str, Any] = {"training": {"eligible": len(data[stat]["train"]), "with_projection": len(rows),
                                               "without_projection": len(data[stat]["train"]) - len(rows)},
                                  "variants": {}}
        for variant in config.variants:
            tuning = tune_stat(stat, variant, rows, extras, config)
            params = config.minutes.params(tuning["chosen"]["params"])
            model, _ = fit_stat(stat, variant, rows, extras, params, tuning["chosen"]["best_rounds"])
            models[(stat, variant)] = model
            preds[f"lightgbm_{variant}"] = model.predict(vrows, extras)
            report["variants"][variant] = {"inputs": list(model.names), "tuning": tuning, "params": params,
                                           "rounds": tuning["chosen"]["best_rounds"],
                                           "importance": importance(model)}
        validation = {name: pb.regression_metrics(y, p) for name, p in preds.items()}
        reference = [n for n in preds if not n.startswith("lightgbm_")]
        strongest = {m: min(reference, key=lambda n: (validation[n][m], n)) for m in ("mae", "rmse")}
        selected_8b = {"pts": "pts_l10", "reb": "reb_rate_l10_x_minutes", "ast": "ast_rate_l10_x_minutes"}[stat]
        reps, seed = config.minutes.bootstrap_reps, config.minutes.seed
        boot = lambda a, b: pm.paired_bootstrap(vrows, y, preds[a], preds[b], reps, seed)
        losses: Dict[str, Any] = {}
        for loss, (_, metric) in LOSSES.items():
            full = f"lightgbm_{loss}_full"
            if full not in preds:
                continue
            ablation = lambda inp: boot(full, f"lightgbm_{loss}_{inp}") if f"lightgbm_{loss}_{inp}" in preds else None
            losses[loss] = {
                "model": full, "tuning_metric": metric,
                "vs_strongest_mae": boot(full, strongest["mae"]), "vs_strongest_rmse": boot(full, strongest["rmse"]),
                "vs_step8b_selected": boot(full, selected_8b),
                "minutes_projection_contribution": ablation("no_minutes_projection"),
                "opponent_contribution": ablation("no_opponent"),
                "subgroups": pm.compare_subgroups(vrows, y, {full: preds[full], strongest[metric]: preds[strongest[metric]]},
                                                  config.minutes, starts, challenger=full, reference=strongest[metric]),
            }
        report.update({
            "validation": validation, "baselines": reference, "strongest_baseline": strongest,
            "step8b_selected": selected_8b, "losses": losses,
            "l1_minus_l2": boot("lightgbm_l1_full", "lightgbm_l2_full") if len(losses) == 2 else None,
            "opponent_coverage": {"validation_with_opponent": int(sum(
                extras[i.key][of.FEATURES[0]] is not None for i in vrows)), "validation": len(vrows)},
        })
        targets[stat] = report
        for k, i in enumerate(vrows):
            predictions.append({"split": "validation", "target": stat, "key": i.key,
                                "start": i.sample.start.isoformat(), "y": float(y[k]),
                                **{n: float(p[k]) for n, p in preds.items()}})
    return Result(manifest, minutes_report, minutes_result.model, oof, folds, targets, models, predictions)


def minutes_comparison(data, extras, blend_weights, params, rounds, config: Config, starts) -> Dict[str, Any]:
    """LightGBM minutes vs the train-fitted linear blend vs L5: validation and out-of-fold training."""
    out: Dict[str, Any] = {"blend_weights_full_train": dict(zip(("intercept", "l3", "l5", "l10"), blend_weights)),
                           "params": params, "rounds": rounds}
    for split in ("validation", "train"):
        rows = [i for i in data[split] if i.key in extras and "pred_minutes_lgbm" in extras[i.key]]
        if not rows:
            continue
        y = np.array([i.y("minutes") for i in rows])
        preds = {"lightgbm": np.array([extras[i.key]["pred_minutes_lgbm"] for i in rows]),
                 "linear_blend": np.array([extras[i.key]["pred_minutes_blend"] for i in rows]),
                 "minutes_l5": np.array([pb.window_mean(i, "minutes", 5) for i in rows])}
        key = "validation" if split == "validation" else "train_out_of_fold"
        out[key] = {name: pb.regression_metrics(y, p) for name, p in preds.items()}
        out[f"{key}_lightgbm_vs_blend"] = pm.paired_bootstrap(rows, y, preds["lightgbm"], preds["linear_blend"],
                                                              config.minutes.bootstrap_reps, config.minutes.seed)
        if split == "validation":
            out["validation_subgroups"] = pm.compare_subgroups(rows, y, preds, config.minutes, starts,
                                                               challenger="lightgbm", reference="linear_blend")
    return out


def importance(model: StatModel) -> List[Dict[str, Any]]:
    gain, split = model.booster.feature_importance("gain"), model.booster.feature_importance("split")
    total = float(gain.sum()) or 1.0
    rows = [{"feature": n, "gain_share": float(g) / total, "splits": int(s)}
            for n, g, s in zip(model.names, gain, split)]
    return sorted(rows, key=lambda r: (-r["gain_share"], r["feature"]))
