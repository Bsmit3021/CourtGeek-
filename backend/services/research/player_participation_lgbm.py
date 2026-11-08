"""Step 8C.3: LightGBM participation classifier with probability calibration. RESEARCH_ONLY.

Predicts whether a listed player appears (1) or does not play (0): the Step 8B
`participation` target, on exactly the Step 8B samples, compared with the 8B
train-rate, L10 appearance-frequency and numpy logistic baselines on the same
validation rows.

What is reused, unchanged
-------------------------
- Samples, labels, eligibility and splits: `player_baselines.split` and
  `datasets`. A DNP row is 0; any stored appearance is 1, including a verified
  zero-minute appearance. An unverified zero-minute appearance would be an
  ambiguous label, so a run refuses one (the 8d54345b warehouse has none).
- Features: `player_features` computes them from finished earlier games only.

Protocol (the validation split is scored once; the test split never)
--------------------------------------------------------------------
1. Tuning: a chronological inner holdout (last `inner_holdout_days` of the
   training split, whole games, embargo). Grid and rounds by inner log loss.
2. Calibration data: chronological out-of-fold probabilities for training
   rows. Each month is scored by a model fitted only on rows that started at
   least one embargo before that month. The calibrators never see the rows
   the final model is fitted on as predictions of that same model, and never
   see validation.
3. Calibration choice (training only): every method is fitted on the
   out-of-fold rows before the inner holdout and scored on the inner holdout.
   The lowest log loss is chosen; ties go to the simpler method.
4. Final: the model is refitted on the full training split; each calibrator is
   refitted on all out-of-fold rows. Validation is out-of-sample for both.

Population
----------
The 8B population is every franchise box-score row whose athlete was listed
in an earlier box score. Listing in the *target* game's box score is itself
post-game information, and the warehouse stores no pregame roster, injury
report or inactive list. `population_audit` rebuilds a pregame candidate set
(listed by this team in one of its last 10 finished games, and with this team
at his latest listing) and measures how far the two differ. Results are
conditional on the historical box-score population.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research.player_stats_lgbm import month_start, next_month

VERSION = "player-participation-lgbm-8c3.1"
LABEL = pb.LABEL
TARGET = "participation"
BASELINES = ("train_rate", "frequency_l10", "logistic")
REFERENCE = "logistic"                      # the selected Step 8B participation baseline
METHODS = ("none", "platt", "isotonic")     # in order of simplicity: ties go left
EPS = 1e-6

FEATURES: Tuple[str, ...] = (
    "dnp_last_10_team_games", "listed_last_10",
    "appearances_l3", "appearances_l5", "appearances_l10",
    "minutes_l3_mean", "minutes_l5_mean", "minutes_l10_mean", "pts_l10_mean",
    "rest_days", "is_home", "season_type", "team_changed_l10", "games_with_team",
)
EXCLUDED_FEATURES = {
    "team_id": "a franchise identifier; rosters turn over, so it memorises seasons rather than generalising",
    "opponent_team_id": "same as team_id",
}


def assert_inputs_safe(names: Sequence[str]) -> None:
    pf.assert_feature_names_safe(names)
    for name in names:
        if (name in pf.BANNED_FEATURES or name in EXCLUDED_FEATURES
                or any(t in name for t in pm.FORBIDDEN_TOKENS)):
            raise pf.LeakageError(f"model input {name!r} is not allowed")


assert_inputs_safe(FEATURES)


@dataclass(frozen=True)
class Config:
    baseline: pb.Config = field(default_factory=pb.Config)
    inner_holdout_days: int = 60
    min_history_days: int = 60
    seed: int = 8031
    learning_rate: float = 0.03
    max_rounds: int = 3000
    early_stopping_rounds: int = 100
    feature_fraction: float = 0.8
    lambda_l2: float = 1.0
    max_bin: int = 255
    grid: Tuple[Tuple[Tuple[str, Any], ...], ...] = tuple(
        (("num_leaves", leaves), ("min_data_in_leaf", leaf_min)) for leaves in (7, 15, 31) for leaf_min in (100, 400))
    platt_l2: float = 1e-3
    bootstrap_reps: int = 2000

    def params(self, tuned: Dict[str, Any]) -> Dict[str, Any]:
        return {"objective": "binary", "metric": "binary_logloss", "learning_rate": self.learning_rate,
                "feature_fraction": self.feature_fraction, "feature_fraction_seed": self.seed,
                "lambda_l2": self.lambda_l2, "max_bin": self.max_bin, "seed": self.seed, "deterministic": True,
                "force_row_wise": True, "num_threads": 1, "verbose": -1, **tuned}


# --------------------------------------------------------------------------- data


def matrix(items: Sequence[pb.Item]) -> np.ndarray:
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


def unverified_zero_minute(items: Sequence[pb.Item]) -> List[str]:
    """Appearances of 0 minutes outside the verified baseline: label ambiguous."""
    return sorted(i.key for i in items if not i.verdict.observation.did_not_play
                  and i.verdict.observation.minutes == 0
                  and pe.ZERO_MINUTE_UNVERIFIED in i.verdict.reasons.get("minutes", ()))


def inner_split(train: Sequence[pb.Item], config: Config) -> Dict[str, List[pb.Item]]:
    return pm.inner_split(train, pm.Config(baseline=config.baseline, inner_holdout_days=config.inner_holdout_days))


# --------------------------------------------------------------------------- model


@dataclass
class ParticipationModel:
    booster: Any
    features: Tuple[str, ...] = FEATURES

    def predict(self, items: Sequence[pb.Item]) -> np.ndarray:
        if tuple(self.booster.feature_name()) != self.features:
            raise ValueError("model inputs do not match FEATURES")
        if not items:
            return np.zeros(0)
        return np.clip(self.booster.predict(matrix(items), num_threads=1), EPS, 1 - EPS)

    def to_string(self) -> str:
        return self.booster.model_to_string()

    @classmethod
    def from_string(cls, text: str) -> "ParticipationModel":
        booster = pm.require_lightgbm().Booster(model_str=text)
        names = tuple(booster.feature_name())
        assert_inputs_safe(names)
        return cls(booster, names)


def fit(items: Sequence[pb.Item], params: Dict[str, Any], rounds: int,
        holdout: Optional[Sequence[pb.Item]] = None, early_stopping: int = 0) -> Tuple[ParticipationModel, int]:
    booster, best = pm.train_booster(matrix(items), labels(items), FEATURES, params, rounds,
                                     None if holdout is None else (matrix(holdout), labels(holdout)), early_stopping)
    return ParticipationModel(booster), best


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    q = np.clip(p, EPS, 1 - EPS)
    return float(-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)))


def tune(train: Sequence[pb.Item], config: Config) -> Dict[str, Any]:
    inner = inner_split(train, config)
    y = labels(inner["inner_holdout"])
    trials = []
    for tuned in config.grid:
        tuned = dict(tuned)
        model, best = fit(inner["inner_train"], config.params(tuned), config.max_rounds,
                          holdout=inner["inner_holdout"], early_stopping=config.early_stopping_rounds)
        p = model.predict(inner["inner_holdout"])
        trials.append({"params": tuned, "best_rounds": best,
                       "inner_holdout": {"log_loss": log_loss(y, p), "brier": float(np.mean((p - y) ** 2))}})
    chosen = min(trials, key=lambda t: (t["inner_holdout"]["log_loss"], json.dumps(t["params"], sort_keys=True)))
    return {"criterion": "lowest inner-holdout log loss", "inner": span(inner), "trials": trials, "chosen": chosen}


def span(parts: Dict[str, Sequence[pb.Item]]) -> Dict[str, Any]:
    return {name: {"samples": len(rows), "first": min((i.sample.start for i in rows), default=None),
                   "last": max((i.sample.start for i in rows), default=None)} for name, rows in parts.items()}


# --------------------------------------------------------------------------- calibration


def logit(p: np.ndarray) -> np.ndarray:
    q = np.clip(p, EPS, 1 - EPS)
    return np.log(q / (1 - q))


@dataclass
class Calibrator:
    method: str
    params: Dict[str, Any]

    def apply(self, p: np.ndarray) -> np.ndarray:
        p = np.asarray(p, dtype=float)
        if self.method == "none":
            out = p
        elif self.method == "platt":
            out = 1.0 / (1.0 + np.exp(-np.clip(self.params["a"] * logit(p) + self.params["b"], -35, 35)))
        elif self.method == "isotonic":
            out = np.interp(p, self.params["x"], self.params["y"])
        else:
            raise ValueError(self.method)
        return np.clip(out, EPS, 1 - EPS)


def fit_platt(p: np.ndarray, y: np.ndarray, l2: float) -> Calibrator:
    """y ~ sigmoid(a * logit(p) + b) by Newton's method; tiny ridge on a for stability."""
    X = np.column_stack([logit(p), np.ones(len(p))])
    w = np.array([1.0, 0.0])
    penalty = np.diag([l2, 0.0])
    for _ in range(100):
        q = 1.0 / (1.0 + np.exp(-np.clip(X @ w, -35, 35)))
        grad = X.T @ (q - y) + penalty @ (w - np.array([1.0, 0.0]))
        hess = (X * (q * (1 - q))[:, None]).T @ X + penalty
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.max(np.abs(step)) < 1e-12:
            break
    return Calibrator("platt", {"a": float(w[0]), "b": float(w[1])})


def fit_isotonic(p: np.ndarray, y: np.ndarray) -> Calibrator:
    """Pool-adjacent-violators on the scores; prediction interpolates between block means."""
    order = np.lexsort((y, p))
    xs, ys = p[order], y[order]
    # merge tied scores first, then pool violators
    ux, start = np.unique(xs, return_index=True)
    sums = np.add.reduceat(ys, start)
    counts = np.diff(np.append(start, len(xs))).astype(float)
    blocks: List[List[float]] = []                     # [sum_y, n, sum_x]
    for x, s, n in zip(ux, sums, counts):
        blocks.append([float(s), float(n), float(x * n)])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            s2, n2, x2 = blocks.pop()
            blocks[-1][0] += s2
            blocks[-1][1] += n2
            blocks[-1][2] += x2
    x = [b[2] / b[1] for b in blocks]
    v = [b[0] / b[1] for b in blocks]
    return Calibrator("isotonic", {"x": x, "y": v, "blocks": len(blocks)})


def fit_calibrator(method: str, p: np.ndarray, y: np.ndarray, config: Config) -> Calibrator:
    if method == "none":
        return Calibrator("none", {})
    if method == "platt":
        return fit_platt(p, y, config.platt_l2)
    if method == "isotonic":
        return fit_isotonic(p, y)
    raise ValueError(method)


def oof_probabilities(train: Sequence[pb.Item], params: Dict[str, Any], rounds: int,
                      config: Config, fit_fn: Callable = None) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Monthly forward-chaining probabilities for training rows: each month by a model of earlier rows only."""
    fit_fn = fit_fn or fit
    train_end, _ = config.baseline.boundaries
    if any(i.sample.start >= train_end for i in train):
        raise pf.LeakageError("out-of-fold calibration data is for training rows only")
    if not train:
        return {}, []
    embargo = dt.timedelta(days=config.baseline.embargo_days)
    fold = month_start(min(i.sample.start for i in train) + dt.timedelta(days=config.min_history_days))
    last = max(i.sample.start for i in train)
    out: Dict[str, Dict[str, Any]] = {}
    folds = []
    while fold <= last:
        end = next_month(fold)
        rows = [i for i in train if fold <= i.sample.start < end]
        fit_rows = [i for i in train if i.sample.start < fold - embargo]
        if rows and fit_rows and len({i.y(TARGET) for i in fit_rows}) == 2:
            model, _ = fit_fn(fit_rows, params, rounds)
            for i, p in zip(rows, model.predict(rows)):
                out[i.key] = {"p": float(p), "fold": fold.isoformat()}
            folds.append({"fold": fold.isoformat(), "fit_rows": len(fit_rows),
                          "fit_last_start": max(i.sample.start for i in fit_rows).isoformat(),
                          "scored_rows": len(rows)})
        fold = end
    return out, folds


def calibrate(train: Sequence[pb.Item], oof: Dict[str, Dict[str, Any]], config: Config) -> Dict[str, Any]:
    """Choose a method on training rows only, then refit every method on all out-of-fold rows."""
    train_end, _ = config.baseline.boundaries
    inner_end = train_end - dt.timedelta(days=config.inner_holdout_days)
    embargo = dt.timedelta(days=config.baseline.embargo_days)
    rows = [i for i in train if i.key in oof]
    fit_rows = [i for i in rows if i.sample.start < inner_end]
    select_rows = [i for i in rows if i.sample.start >= inner_end + embargo]

    def arrays(rs):
        return np.array([oof[i.key]["p"] for i in rs]), labels(rs)

    selection = {}
    if fit_rows and select_rows:
        pf_, yf = arrays(fit_rows)
        ps, ys = arrays(select_rows)
        for method in METHODS:
            c = fit_calibrator(method, pf_, yf, config)
            q = c.apply(ps)
            selection[method] = {"log_loss": log_loss(ys, q), "brier": float(np.mean((q - ys) ** 2)),
                                 "ece": pb.calibration(ys, q, config.baseline.calibration_bins)["ece"]}
        chosen = min(METHODS, key=lambda m: (round(selection[m]["log_loss"], 12), METHODS.index(m)))
    else:
        chosen = "none"
    pa, ya = arrays(rows)
    final = {m: fit_calibrator(m, pa, ya, config) for m in METHODS}
    return {"criterion": "lowest log loss on the inner holdout, calibrators fitted on earlier out-of-fold rows",
            "fit": span({"calibration_fit": fit_rows, "calibration_select": select_rows, "all_oof": rows}),
            "selection": selection, "chosen": chosen,
            "fit_keys_sha256": pb.keys_digest(rows),
            "calibrators": {m: asdict(c) for m, c in final.items()}, "_objects": final}


# --------------------------------------------------------------------------- evaluation


def auc(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    pos, neg = int(y.sum()), int(len(y) - y.sum())
    if not pos or not neg:
        return None
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    sp = p[order]
    i = 0
    while i < len(sp):
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def metrics(y: np.ndarray, p: np.ndarray, bins: int) -> Dict[str, Any]:
    m = pb.classification_metrics(y, p, bins)
    m["auc"] = auc(y, p)
    m["mean_predicted"] = float(p.mean())
    return m


def paired_bootstrap(items: Sequence[pb.Item], y: np.ndarray, challenger: np.ndarray, reference: np.ndarray,
                     bins: int, reps: int, seed: int) -> Dict[str, Any]:
    """Brier, log loss and ECE differences (challenger - reference), resampling whole games."""
    ids = {g: n for n, g in enumerate(sorted({i.sample.game_id for i in items}))}
    cluster = np.array([ids[i.sample.game_id] for i in items], dtype=int)
    k = len(ids)
    edges = np.linspace(0.0, 1.0, bins + 1)[1:-1]

    def sums(values):
        return np.bincount(cluster, weights=values, minlength=k)

    n_c = np.bincount(cluster, minlength=k).astype(float)
    parts = {}
    for name, p in (("c", challenger), ("r", reference)):
        q = np.clip(p, EPS, 1 - EPS)
        ll = -(y * np.log(q) + (1 - y) * np.log(1 - q))
        b = np.digitize(p, edges)
        parts[name] = {"brier": sums((p - y) ** 2), "log_loss": sums(ll),
                       "bin_p": np.stack([sums(np.where(b == j, p, 0.0)) for j in range(bins)], 1),
                       "bin_y": np.stack([sums(np.where(b == j, y, 0.0)) for j in range(bins)], 1)}

    def stat(weights):
        n = weights @ n_c
        out = {}
        for name, s in parts.items():
            out[name] = {"brier": weights @ s["brier"] / n, "log_loss": weights @ s["log_loss"] / n,
                         "ece": float(np.abs(weights @ s["bin_p"] - weights @ s["bin_y"]).sum() / n)}
        return {m: out["c"][m] - out["r"][m] for m in ("brier", "log_loss", "ece")}

    point = stat(np.ones(k))
    rng = np.random.default_rng(seed)
    draws = {m: [] for m in point}
    for _ in range(reps):
        w = np.bincount(rng.integers(0, k, k), minlength=k).astype(float)
        for m, v in stat(w).items():
            draws[m].append(v)
    out: Dict[str, Any] = {"unit": "game", "games": k, "reps": reps, "seed": seed}
    for m, v in point.items():
        d = np.array(draws[m])
        out[f"{m}_difference"] = float(v)
        out[f"{m}_difference_ci95"] = [float(np.quantile(d, 0.025)), float(np.quantile(d, 0.975))]
        out[f"p_challenger_better_{m}"] = float(np.mean(d < 0))
    return out


# --------------------------------------------------------------------------- population


CANDIDATE_RULE = ("A candidate for team T's game g was listed by T in one of T's last 10 games that had "
                  "finished by g's cutoff (start + 4 h), and was with T at his most recent such listing. "
                  "Only earlier box scores are read; the target game's box score only scores the audit.")


def _listings(items: Sequence[pb.Item]):
    """Team schedules, per-game listings and per-athlete listing history, from franchise rows."""
    listed: Dict[Tuple[int, str], set] = defaultdict(set)
    team_games: Dict[int, Dict[str, dt.datetime]] = defaultdict(dict)
    history: Dict[str, List[Tuple[dt.datetime, int]]] = defaultdict(list)
    for i in items:
        o = i.verdict.observation
        if not o.franchise_game:
            continue
        listed[(o.team_id, o.game_id)].add(o.athlete_id)
        team_games[o.team_id][o.game_id] = i.sample.start
        history[o.athlete_id].append((i.sample.start, o.team_id))
    schedule = {t: sorted((s, g) for g, s in games.items()) for t, games in team_games.items()}
    for rows in history.values():
        rows.sort()
    return listed, schedule, history


def _pool(team: int, cutoff: dt.datetime, listed, schedule, history, window: int) -> set:
    usable = cutoff - pf.POSTGAME_LAG
    games = schedule.get(team, [])
    k = bisect.bisect_right([s for s, _ in games], usable)
    recent = set().union(*(listed[(team, g)] for _, g in games[max(0, k - window):k])) if k else set()
    out = set()
    for a in recent:
        rows = history[a]
        j = bisect.bisect_right([s for s, _ in rows], usable)
        if j and rows[j - 1][1] == team:
            out.add(a)
    return out


def population_audit(items: Sequence[pb.Item], window: int = 10) -> Tuple[Dict[str, bool], Dict[str, Any]]:
    """For every franchise row: was the athlete a pregame candidate (CANDIDATE_RULE)?"""
    listed, schedule, history = _listings(items)
    cache: Dict[Tuple[int, str], set] = {}
    candidate: Dict[str, bool] = {}
    for i in items:
        o = i.verdict.observation
        if not o.franchise_game:
            continue
        key = (o.team_id, o.game_id)
        if key not in cache:
            cache[key] = _pool(o.team_id, i.sample.cutoff, listed, schedule, history, window)
        candidate[i.key] = o.athlete_id in cache[key]
    return candidate, {"window_team_games": window, "rule": CANDIDATE_RULE}


def pregame_only_candidates(items: Sequence[pb.Item], games: set, window: int = 10) -> int:
    """Pregame candidates for `games` who are absent from that game's box score: no label exists."""
    listed, schedule, history = _listings(items)
    absent = 0
    for team, sched in schedule.items():
        for start, g in sched:
            if g in games:
                absent += len(_pool(team, start, listed, schedule, history, window) - listed[(team, g)])
    return absent


def audit_summary(rows: Sequence[pb.Item], candidate: Dict[str, bool]) -> Dict[str, Any]:
    y = labels(rows)
    flag = np.array([candidate.get(i.key, False) for i in rows])
    out = {"samples": len(rows), "pregame_candidates": int(flag.sum()),
           "coverage": float(flag.mean()) if len(rows) else None}
    for name, mask in (("pregame_candidate", flag), ("box_score_only", ~flag)):
        out[name] = {"n": int(mask.sum()), "played_rate": float(y[mask].mean()) if mask.any() else None}
    return out


# --------------------------------------------------------------------------- subgroups


def extra_groups(item: pb.Item, candidate: Dict[str, bool]) -> List[str]:
    f = item.sample.features
    listed, dnp = f["listed_last_10"] or 0, f["dnp_last_10_team_games"] or 0
    groups = ["listed_l10_lt5" if listed < 5 else "listed_l10_5_9" if listed < 10 else "listed_l10_full",
              "dnp_l10_none" if dnp == 0 else "dnp_l10_1_3" if dnp <= 3 else "dnp_l10_4_plus",
              "team_changed_l10" if f["team_changed_l10"] else "same_team_l10",
              "pregame_candidate" if candidate.get(item.key) else "box_score_only"]
    if f["rest_days"] is not None:
        groups.append("back_to_back" if f["rest_days"] < 1.5 else "rested")
    if f["minutes_l10_mean"] is None:
        groups.append("no_prior_appearance")
    return groups


def compare_subgroups(items, y, preds: Dict[str, np.ndarray], config: Config, starts, candidate,
                      challenger: str, reference: str = REFERENCE) -> Dict[str, Any]:
    groups: Dict[str, List[int]] = {}
    for idx, item in enumerate(items):
        for g in pb.subgroups(item, config.baseline, starts) + extra_groups(item, candidate):
            groups.setdefault(g, []).append(idx)
    out = {}
    bins = config.baseline.calibration_bins
    for g, idx in sorted(groups.items()):
        idx = np.array(idx)
        scored = {}
        for name, p in preds.items():
            m = pb.classification_metrics(y[idx], p[idx], bins)
            scored[name] = {"brier": m["brier"], "log_loss": m["log_loss"], "ece": m["calibration"]["ece"],
                            "mean_predicted": float(p[idx].mean())}
        out[g] = {"n": int(len(idx)), "base_rate": float(y[idx].mean()),
                  "reliable": len(idx) >= config.baseline.min_reliable_subgroup,
                  "log_loss_difference": scored[challenger]["log_loss"] - scored[reference]["log_loss"],
                  "brier_difference": scored[challenger]["brier"] - scored[reference]["brier"], **scored}
    return out


def importance(model: ParticipationModel) -> Dict[str, Any]:
    return pm.importance(model)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- run


@dataclass
class Result:
    split_manifest: Dict[str, Any]
    tuning: Dict[str, Any]
    params: Dict[str, Any]
    model: ParticipationModel
    calibration: Dict[str, Any]
    calibrators: Dict[str, Calibrator]
    metrics: Dict[str, Any]
    importance: Dict[str, Any]
    population: Dict[str, Any]
    predictions: List[Dict[str, Any]]


def run(items: Sequence[pb.Item], config: Config, *,
        on_frozen: Callable[[Dict[str, Any]], None] = lambda m: None) -> Result:
    pm.require_lightgbm()
    parts = pb.split(items, config.baseline)
    data = pb.datasets(parts)[TARGET]
    ambiguous = unverified_zero_minute(data["train"] + data["validation"] + data["test"])
    if ambiguous:
        raise pf.LeakageError(f"unverified zero-minute appearances have ambiguous labels: {ambiguous[:5]}")
    starts = pb.season_starts(items)
    manifest = json.loads(json.dumps({
        "label": LABEL, "version": VERSION, "target": TARGET, "baseline_config": asdict(config.baseline),
        "eligible": {name: len(rows) for name, rows in data.items()},
        "ranges": {name: {"first": min((i.sample.start for i in rows), default=None),
                          "last": max((i.sample.start for i in rows), default=None),
                          "games": len({i.sample.game_id for i in rows})} for name, rows in data.items()},
        "labels": {name: {"played": int(labels(rows).sum()), "dnp": int(len(rows) - labels(rows).sum())}
                   for name, rows in data.items() if name != "test"},
        "unverified_zero_minute_rows": 0,
        "test_keys_sha256": pb.keys_digest(data["test"]),
        "test_evaluated": False,
    }, default=str))
    on_frozen(manifest)                                     # the test set is fixed, and never predicted

    train, rows = data["train"], data["validation"]
    tuning = tune(train, config)
    chosen = tuning["chosen"]
    params = config.params(chosen["params"])
    oof, folds = oof_probabilities(train, params, chosen["best_rounds"], config)
    calibration = calibrate(train, oof, config)
    calibration["folds"] = folds
    calibrators: Dict[str, Calibrator] = calibration.pop("_objects")
    model, _ = fit(train, params, chosen["best_rounds"])

    y = labels(rows)
    bins = config.baseline.calibration_bins
    raw = model.predict(rows)
    preds: Dict[str, np.ndarray] = {f"lightgbm_{m}": calibrators[m].apply(raw) for m in METHODS}
    baselines, logistic = pb.participation_candidates(train, config.baseline)
    preds.update({name: baselines[name](rows) for name in BASELINES})
    selected = f"lightgbm_{calibration['chosen']}"
    validation = {name: metrics(y, p, bins) for name, p in preds.items()}

    boot = lambda a, b: paired_bootstrap(rows, y, preds[a], preds[b], bins, config.bootstrap_reps, config.seed)
    comparisons = {f"{selected}_vs_{REFERENCE}": boot(selected, REFERENCE),
                   f"{selected}_vs_frequency_l10": boot(selected, "frequency_l10")}
    for m in METHODS:
        if f"lightgbm_{m}" != selected:
            comparisons[f"{selected}_vs_lightgbm_{m}"] = boot(selected, f"lightgbm_{m}")

    _, validation_end = config.baseline.boundaries
    every = [i for i in items if i.sample.start < validation_end]   # the test split is not read
    candidate, rule = population_audit(every)
    population = {"label": LABEL, **rule,
                  "roster_snapshots": "none stored: no pregame roster, injury report or inactive list",
                  "train": audit_summary(train, candidate), "validation": audit_summary(rows, candidate),
                  "validation_pregame_only_candidates_absent_from_box_score":
                      pregame_only_candidates(
                      every, {i.sample.game_id for i in parts["validation"]})}
    pre = np.array([candidate.get(i.key, False) for i in rows], dtype=bool)

    metrics_doc = {
        "label": LABEL, "provisional": True, "target": TARGET, "reference": REFERENCE, "selected": selected,
        "selected_on": "training-only calibration holdout (validation not used to choose)",
        "validation": validation, "validation_comparisons": comparisons,
        "validation_subgroups": compare_subgroups(rows, y, preds, config, starts, candidate, selected),
        "validation_pregame_candidates_only": {name: metrics(y[pre], p[pre], bins)
                                               for name, p in preds.items()} if pre.any() else None,
        "training": {"samples": len(train), "rounds": chosen["best_rounds"], "base_rate": float(labels(train).mean())},
        "logistic_baseline": asdict(logistic),
        "test": "not evaluated in Step 8C.3",
    }
    predictions = [{"split": "validation", "key": i.key, "start": i.sample.start.isoformat(), "y": float(y[k]),
                    "pregame_candidate": int(candidate.get(i.key, False)),
                    **{name: float(p[k]) for name, p in preds.items()}} for k, i in enumerate(rows)]
    return Result(manifest, tuning, params, model, calibration, calibrators, metrics_doc, importance(model),
                  population, predictions)
