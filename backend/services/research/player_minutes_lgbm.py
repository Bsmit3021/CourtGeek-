"""Step 8C.1: LightGBM minutes challenger. RESEARCH_ONLY and provisional.

Predicts minutes for a player who appears (the Step 8B `minutes` target), and
is compared with the selected Step 8B baseline, the L5 average, on exactly the
same validation samples.

What is reused, unchanged
-------------------------
- Samples, eligibility and splits: `player_baselines.split` and `datasets`,
  so the boundaries, the one-day embargo, the frozen test keys and every Task 4
  exclusion are the 8B ones.
- Features: `player_features` computes them from finished earlier games only;
  this module reads a fixed subset of those names and nothing else.

Tuning never sees the validation or test split. A chronological inner holdout
is carved from the end of the training split (whole games, with the same
embargo); the grid and the number of boosting rounds are chosen there. The
chosen configuration is then refitted on the full training split and scored
once on validation. The test split is never predicted here.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb

try:  # research-only dependency (requirements-research.txt)
    import lightgbm as lgb
except ImportError:  # pragma: no cover - exercised only without the extra installed
    lgb = None

VERSION = "player-minutes-lgbm-8c1.1"
LABEL = pb.LABEL
TARGET = "minutes"
BASELINE = "minutes_l5"

#: The model's inputs, in column order. Every name is an approved pregame
#: feature from player_features; see `assert_inputs_safe`.
FEATURES: Tuple[str, ...] = (
    "minutes_l3_mean", "minutes_l5_mean", "minutes_l10_mean",
    "pts_l3_mean", "pts_l5_mean", "pts_l10_mean",
    "reb_l3_mean", "reb_l5_mean", "reb_l10_mean",
    "ast_l3_mean", "ast_l5_mean", "ast_l10_mean",
    "dnp_last_10_team_games", "listed_last_10", "rest_days", "is_home", "season_type",
    "team_changed_l10", "games_with_team",
)
#: Approved features deliberately left out, with the reason.
EXCLUDED_FEATURES = {
    "team_id": "a franchise identifier; rosters turn over, so it memorises seasons rather than generalising",
    "opponent_team_id": "same as team_id",
    "appearances_l3": "constant (= 3) on every value-eligible sample",
    "appearances_l5": "constant (= 5) on every value-eligible sample",
    "appearances_l10": "constant (= 10) on every value-eligible sample",
}
#: Substrings that must never appear in an input name: the target row's own
#: values, post-game status and any market input.
FORBIDDEN_TOKENS = ("starter", "ejected", "did_not_play", "dnp_reason", "odds", "line", "spread", "ml_",
                    "total_points", "score", "margin", "winner", "observed_at", "source", "target", "label")
MINUTES_CEILING = 60.0


def require_lightgbm():
    if lgb is None:
        raise RuntimeError("lightgbm is not installed; pip install -r requirements-research.txt")
    return lgb


def assert_inputs_safe(names: Sequence[str]) -> None:
    pf.assert_feature_names_safe(names)
    for name in names:
        if name in pf.BANNED_FEATURES or name in EXCLUDED_FEATURES or any(t in name for t in FORBIDDEN_TOKENS):
            raise pf.LeakageError(f"model input {name!r} is not allowed")


assert_inputs_safe(FEATURES)


@dataclass(frozen=True)
class Config:
    baseline: pb.Config = field(default_factory=pb.Config)
    inner_holdout_days: int = 60
    seed: int = 8031
    learning_rate: float = 0.03
    max_rounds: int = 3000
    early_stopping_rounds: int = 100
    feature_fraction: float = 0.8
    lambda_l2: float = 1.0
    max_bin: int = 255
    #: A deliberately small grid: two losses x two tree sizes x two leaf minimums.
    grid: Tuple[Tuple[Tuple[str, Any], ...], ...] = tuple(
        (("objective", obj), ("num_leaves", leaves), ("min_data_in_leaf", leaf_min))
        for obj in ("regression", "regression_l1") for leaves in (15, 31) for leaf_min in (100, 400))
    bootstrap_reps: int = 2000

    def params(self, tuned: Dict[str, Any]) -> Dict[str, Any]:
        return {"learning_rate": self.learning_rate, "feature_fraction": self.feature_fraction,
                "feature_fraction_seed": self.seed, "lambda_l2": self.lambda_l2, "max_bin": self.max_bin,
                "seed": self.seed, "deterministic": True, "force_row_wise": True, "num_threads": 1,
                "verbose": -1, "metric": "l1", **tuned}


# --------------------------------------------------------------------------- data


def matrix(items: Sequence[pb.Item]) -> np.ndarray:
    """The input matrix, in FEATURES order. A missing input stays missing (NaN)."""
    rows = []
    for i in items:
        f = i.sample.features
        missing = [n for n in FEATURES if n not in f]
        if missing:
            raise KeyError(f"{i.key}: inputs not computed: {missing}")
        rows.append([np.nan if f[n] is None else float(f[n]) for n in FEATURES])
    return np.array(rows, dtype=float).reshape(len(rows), len(FEATURES))


def labels(items: Sequence[pb.Item]) -> np.ndarray:
    return np.array([i.y(TARGET) for i in items], dtype=float)


def inner_split(train: Sequence[pb.Item], config: Config) -> Dict[str, List[pb.Item]]:
    """The last `inner_holdout_days` of the training split, by whole games, with the embargo."""
    train_end, _ = config.baseline.boundaries
    inner_end = train_end - dt.timedelta(days=config.inner_holdout_days)
    parts = pf.chronological_split([i.sample for i in train], train_end=inner_end, validation_end=train_end,
                                   embargo=dt.timedelta(days=config.baseline.embargo_days))
    lookup = {(i.sample.game_id, i.sample.athlete_id): i for i in train}
    out = {name: [lookup[(s.game_id, s.athlete_id)] for s in parts[name]] for name in ("train", "validation")}
    if parts["test"]:
        raise pf.LeakageError("training items found after the training boundary")
    return {"inner_train": out["train"], "inner_holdout": out["validation"]}


# --------------------------------------------------------------------------- model


@dataclass
class MinutesModel:
    booster: Any
    features: Tuple[str, ...] = FEATURES

    def predict(self, items: Sequence[pb.Item]) -> np.ndarray:
        if tuple(self.booster.feature_name()) != self.features:
            raise ValueError("model inputs do not match FEATURES")
        if not items:
            return np.zeros(0)
        return np.clip(self.booster.predict(matrix(items), num_threads=1), 0.0, MINUTES_CEILING)

    def to_string(self) -> str:
        return self.booster.model_to_string()

    @classmethod
    def from_string(cls, text: str) -> "MinutesModel":
        booster = require_lightgbm().Booster(model_str=text)
        names = tuple(booster.feature_name())
        assert_inputs_safe(names)
        return cls(booster, names)


def train_booster(X: np.ndarray, y: np.ndarray, names: Sequence[str], params: Dict[str, Any], rounds: int,
                  holdout: Optional[Tuple[np.ndarray, np.ndarray]] = None, early_stopping: int = 0):
    """Train on (X, y); with a holdout, early-stop on it, then refit exactly the best number of rounds."""
    lib = require_lightgbm()
    train = lib.Dataset(X, y, feature_name=list(names), free_raw_data=False,
                        params={"max_bin": params["max_bin"], "verbose": -1})
    kwargs: Dict[str, Any] = {}
    if holdout is not None:
        kwargs["valid_sets"] = [lib.Dataset(holdout[0], holdout[1], reference=train)]
        kwargs["valid_names"] = ["inner_holdout"]
        kwargs["callbacks"] = [lib.early_stopping(early_stopping, first_metric_only=True, verbose=False)]
    booster = lib.train(params, train, num_boost_round=rounds, **kwargs)
    best = booster.best_iteration if holdout is not None and booster.best_iteration > 0 else rounds
    if holdout is not None:
        booster = lib.train(params, train, num_boost_round=best)   # a clean model of exactly `best` rounds
    return booster, best


def fit(items: Sequence[pb.Item], params: Dict[str, Any], rounds: int,
        holdout: Optional[Sequence[pb.Item]] = None, early_stopping: int = 0) -> Tuple[MinutesModel, int]:
    booster, best = train_booster(matrix(items), labels(items), FEATURES, params, rounds,
                                  None if holdout is None else (matrix(holdout), labels(holdout)), early_stopping)
    return MinutesModel(booster), best


def tune(train: Sequence[pb.Item], config: Config) -> Dict[str, Any]:
    inner = inner_split(train, config)
    y = labels(inner["inner_holdout"])
    trials = []
    for tuned in config.grid:
        tuned = dict(tuned)
        model, best = fit(inner["inner_train"], config.params(tuned), config.max_rounds,
                          holdout=inner["inner_holdout"], early_stopping=config.early_stopping_rounds)
        trials.append({"params": tuned, "best_rounds": best,
                       "inner_holdout": pb.regression_metrics(y, model.predict(inner["inner_holdout"]))})
    chosen = min(trials, key=lambda t: (t["inner_holdout"]["mae"], json.dumps(t["params"], sort_keys=True)))
    baseline = np.array([pb.window_mean(i, "minutes", 5) for i in inner["inner_holdout"]])
    return {"criterion": "lowest inner-holdout MAE", "inner": {
        name: {"samples": len(rows), "first": min((i.sample.start for i in rows), default=None),
               "last": max((i.sample.start for i in rows), default=None)} for name, rows in inner.items()},
        "inner_holdout_minutes_l5": pb.regression_metrics(y, baseline),
        "trials": trials, "chosen": chosen}


# --------------------------------------------------------------------------- evaluation


def paired_bootstrap(items: Sequence[pb.Item], y: np.ndarray, challenger: np.ndarray, baseline: np.ndarray,
                     reps: int, seed: int) -> Dict[str, Any]:
    """MAE and RMSE differences (challenger - baseline), resampling whole games."""
    games: Dict[str, List[int]] = {}
    for idx, i in enumerate(items):
        games.setdefault(i.sample.game_id, []).append(idx)
    clusters = [np.array(v) for _, v in sorted(games.items())]
    abs_c, abs_b = np.abs(challenger - y), np.abs(baseline - y)
    sq_c, sq_b = (challenger - y) ** 2, (baseline - y) ** 2
    rng = np.random.default_rng(seed)
    mae, rmse = [], []
    for _ in range(reps):
        idx = np.concatenate([clusters[k] for k in rng.integers(0, len(clusters), len(clusters))])
        mae.append(abs_c[idx].mean() - abs_b[idx].mean())
        rmse.append(np.sqrt(sq_c[idx].mean()) - np.sqrt(sq_b[idx].mean()))
    mae, rmse = np.array(mae), np.array(rmse)
    return {"unit": "game", "games": len(clusters), "reps": reps, "seed": seed,
            "mae_difference": float(abs_c.mean() - abs_b.mean()),
            "mae_difference_ci95": [float(np.quantile(mae, 0.025)), float(np.quantile(mae, 0.975))],
            "p_challenger_better_mae": float(np.mean(mae < 0)),
            "rmse_difference": float(np.sqrt(sq_c.mean()) - np.sqrt(sq_b.mean())),
            "rmse_difference_ci95": [float(np.quantile(rmse, 0.025)), float(np.quantile(rmse, 0.975))],
            "p_challenger_better_rmse": float(np.mean(rmse < 0))}


def extra_groups(item: pb.Item) -> List[str]:
    f = item.sample.features
    groups = ["team_changed_l10" if f["team_changed_l10"] else "same_team_l10"]
    if f["rest_days"] is not None:
        groups.append("back_to_back" if f["rest_days"] < 1.5 else "rested")
    m = f["minutes_l10_mean"]
    groups.append("minutes_l10_lt10" if m < 10 else "minutes_l10_10_20" if m < 20
                  else "minutes_l10_20_30" if m < 30 else "minutes_l10_30_plus")
    return groups


def compare_subgroups(items, y, preds: Dict[str, np.ndarray], config: Config, starts,
                      challenger: str = "lightgbm", reference: str = BASELINE) -> Dict[str, Any]:
    groups: Dict[str, List[int]] = {}
    for idx, item in enumerate(items):
        for g in pb.subgroups(item, config.baseline, starts) + extra_groups(item):
            groups.setdefault(g, []).append(idx)
    out = {}
    for g, idx in sorted(groups.items()):
        scored = {name: pb.regression_metrics(y[idx], p[idx]) for name, p in preds.items()}
        out[g] = {"n": len(idx), "reliable": len(idx) >= config.baseline.min_reliable_subgroup,
                  "mae_difference": scored[challenger]["mae"] - scored[reference]["mae"], **scored}
    return out


def importance(model: MinutesModel) -> Dict[str, Any]:
    gain = model.booster.feature_importance("gain")
    split = model.booster.feature_importance("split")
    total_gain, total_split = float(gain.sum()) or 1.0, float(split.sum()) or 1.0
    rows = [{"feature": n, "gain": float(g), "gain_share": float(g) / total_gain, "splits": int(s),
             "split_share": float(s) / total_split} for n, g, s in zip(model.features, gain, split)]
    return {"importance": sorted(rows, key=lambda r: (-r["gain"], r["feature"]))}


@dataclass
class Result:
    split_manifest: Dict[str, Any]
    tuning: Dict[str, Any]
    params: Dict[str, Any]
    model: MinutesModel
    metrics: Dict[str, Any]
    importance: Dict[str, Any]
    predictions: List[Dict[str, Any]]


def run(items: Sequence[pb.Item], config: Config, *,
        on_frozen: Callable[[Dict[str, Any]], None] = lambda m: None) -> Result:
    require_lightgbm()
    parts = pb.split(items, config.baseline)
    data = pb.datasets(parts)[TARGET]
    starts = pb.season_starts(items)
    manifest = json.loads(json.dumps({
        "label": LABEL, "version": VERSION, "target": TARGET, "baseline_config": asdict(config.baseline),
        "eligible": {name: len(rows) for name, rows in data.items()},
        "ranges": {name: {"first": min((i.sample.start for i in rows), default=None),
                          "last": max((i.sample.start for i in rows), default=None),
                          "games": len({i.sample.game_id for i in rows})} for name, rows in data.items()},
        "test_keys_sha256": pb.keys_digest(data["test"]),
        "test_evaluated": False,
    }, default=str))
    on_frozen(manifest)                                     # the test set is fixed, and never predicted

    tuning = tune(data["train"], config)
    chosen = tuning["chosen"]
    params = config.params(chosen["params"])
    model, _ = fit(data["train"], params, chosen["best_rounds"])

    rows = data["validation"]
    y = labels(rows)
    preds = {"lightgbm": model.predict(rows),
             **{name: np.array([fn(i) for i in rows]) for name, fn in pb.minutes_candidates().items()}}
    validation = {name: pb.regression_metrics(y, p) for name, p in preds.items()}
    raw = model.booster.predict(matrix(rows), num_threads=1) if rows else np.zeros(0)
    metrics = {
        "label": LABEL, "provisional": True, "target": TARGET, "baseline": BASELINE,
        "validation": validation,
        "validation_vs_baseline": paired_bootstrap(rows, y, preds["lightgbm"], preds[BASELINE],
                                                   config.bootstrap_reps, config.seed) if rows else None,
        "validation_subgroups": compare_subgroups(rows, y, {"lightgbm": preds["lightgbm"],
                                                            BASELINE: preds[BASELINE]}, config, starts),
        "clipped_predictions": {"below_zero": int(np.sum(raw < 0)), "above_ceiling": int(np.sum(raw > MINUTES_CEILING))},
        "training": {"samples": len(data["train"]), "rounds": chosen["best_rounds"],
                     "label_mean": float(labels(data["train"]).mean()) if data["train"] else None},
        "test": "not evaluated in Step 8C.1",
    }
    predictions = [{"split": "validation", "key": i.key, "start": i.sample.start.isoformat(), "y": float(y[k]),
                    "lightgbm": float(preds["lightgbm"][k]), BASELINE: float(preds[BASELINE][k])}
                   for k, i in enumerate(rows)]
    return Result(manifest, tuning, params, model, metrics, importance(model), predictions)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
