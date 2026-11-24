"""WP-F.2B.2: calibration of the conditional threshold probabilities.

RESEARCH_ONLY. A calibrated probability is still not a validated one. This
step makes the WP-F.2B.1 probabilities match observed frequencies on a
documented chronological protocol; deciding whether they are fit to act on
is WP-F.3, under `prospective_protocol`. Nothing here may be published, and
no output may reach an Action Pill.

Why one calibrator per statistic, and never one per threshold
-------------------------------------------------------------
WP-F.2B.1 guarantees P(stat > t) is non-increasing in t for a fixed
player-game, by construction and by audit. Calibration must not break that.

A calibration map is a function g on [0, 1]. If g is **non-decreasing**, then
for t1 < t2 the raw model already gives p(t1) >= p(t2), so g(p(t1)) >=
g(p(t2)) and the calibrated curve is non-increasing too. Monotonicity is
preserved exactly, for every player-game, with no further checking needed on
the composite — the proof is in the shape of g.

That argument requires **one g per statistic**, shared by every threshold.
Fitting an independent calibrator per threshold destroys it: 28 separately
estimated maps have 28 separate sampling errors, and nothing stops the map at
9.5 from lifting its probability above the map at 8.5 for the same player.
That is the contradiction the brief forbids. `per_threshold_crossings`
measures how many such crossings independent per-threshold maps actually
create, so the single-map design rests on a count rather than on this
paragraph. `assert_non_decreasing` then proves the chosen g is non-decreasing
on a dense probe before it is ever applied, and `monotonicity_after` re-walks
the real grids on the finished pipeline.

Reused rather than rebuilt
--------------------------
The calibrators are `player_participation_lgbm`'s own: `fit_platt` (Newton,
tiny ridge) and `fit_isotonic` (pool-adjacent-violators), with `none` as the
honest third option. Both are monotone families, which is exactly why they
are mathematically appropriate here. The method is chosen the way 8C.3
chooses it — lowest log loss on a chronological inner holdout, ties going to
the simpler method.

Temporal integrity, stated plainly
----------------------------------
**The validation split is already spent as evidence.** WP-F.2B.1 chose the
arm, the tree shape and the stopping round with validation log loss in view,
so a calibration metric measured on those same player-games is not
independent performance evidence, however good it looks. Two protocols are
therefore run and reported separately:

    oof_train       primary. Monthly forward-chaining out-of-fold
                    probabilities on the TRAINING split only, each month
                    scored by a model fitted on earlier training rows with
                    the embargo. The calibrator never sees a validation row.
                    Validation is then a measurement surface, labelled
                    not-independent.

    val_early_late  secondary. Fitted on early validation, measured on late
                    validation across the embargo. It shows whether the map
                    transfers forward, and it is *also* not independent: the
                    same period informed model selection.

The test split is never fitted, tuned, selected on, calibrated against or
measured. `forbid_test_items` raises on contact. Independent evidence has to
come from WP-F.3; this module records that fact in its own manifest rather
than leaving it to be inferred.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_participation_lgbm as pp
from backend.services.research import player_stats_lgbm as ps
from backend.services.research import threshold_probability as tp

VERSION = "threshold-calibration-f2b2.1"
LABEL = "RESEARCH_ONLY"
#: The calibration itself is fitted. Whether it is *validated* is WP-F.3's
#: decision and is not recorded here as anything but "no".
INDEPENDENTLY_EVALUATED = False
EVALUATION_REFERENCE = "pending: WP-F.3 under prospective_protocol-1"

#: In order of simplicity, ties going left. All three are monotone maps.
METHODS = pp.METHODS
PROTOCOLS = ("oof_train", "val_early_late")
PRIMARY_PROTOCOL = "oof_train"
EPS = tp.EPS


class CalibrationError(ValueError):
    """A calibration that would break a guarantee rather than keep one."""


class AmbiguousPrediction(ValueError):
    """More than one record answers the same player-game-stat-threshold."""


# --------------------------------------------------------------------- the protocol


def build_protocol() -> Dict[str, Any]:
    """The documented chronological calibration protocol."""
    return {
        "version": VERSION,
        "label": LABEL,
        "scope": ("Calibration of the WP-F.2B.1 conditional threshold-probability models for "
                  "PTS, REB and AST. Nothing is published and no direction is stated."),
        "candidate": "no_minutes_all_train (primary); full_oof_cohort kept as a research comparator",
        "map": {
            "shape": "one non-decreasing map per statistic, shared by every threshold",
            "family": list(METHODS),
            "selection": "lowest log loss on a chronological inner holdout; ties to the simpler method",
            "monotonicity": ("a non-decreasing map composed with a threshold-non-increasing model is "
                             "threshold-non-increasing; the map is proved non-decreasing on a dense "
                             "probe before use and the composite is re-audited on the real grids"),
            "forbidden": ("independent per-threshold calibrators, which carry independent sampling "
                          "error and can cross; the crossings they would create are measured and reported"),
        },
        "protocols": {
            "oof_train": {
                "role": "primary",
                "fit_data": "monthly forward-chaining out-of-fold probabilities on the training split only",
                "fold_rule": ("each calendar month of training is scored by a model fitted on training rows "
                              "starting more than the embargo before that month; a warm-up of "
                              "min_history_days precedes the first fold"),
                "selection_data": "the last inner_holdout_days of the training split, across the embargo",
                "validation_role": "measurement only",
                "independent": False,
                "why_not_independent": ("WP-F.2B.1 selected the arm, the tree shape and the stopping round "
                                        "with validation log loss in view, so a metric measured on those "
                                        "player-games is not independent evidence of performance"),
            },
            "val_early_late": {
                "role": "secondary",
                "fit_data": "the earlier part of the validation split",
                "measure_data": "the later part, separated by the embargo",
                "independent": False,
                "why_not_independent": "the same validation period already informed model selection",
            },
        },
        "grouping": {
            "unit": "player-game for folds, game for uncertainty",
            "rule": ("a player-game's threshold rows share one start, so no fold, fit set or measurement set "
                     "ever divides them; intervals resample whole games with all their players and thresholds"),
        },
        "test_split": {
            "used_for": [],
            "rule": "never fitted, tuned, selected on, calibrated against or measured; contact raises",
        },
        "release": {
            "independently_evaluated": INDEPENDENTLY_EVALUATED,
            "evaluation_reference": EVALUATION_REFERENCE,
            "rule": ("no boolean in any record authorises release. A record is releasable only when a "
                     "completed independent evaluation is named, and none exists yet."),
        },
    }


def protocol_sha256(protocol: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(protocol, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


# --------------------------------------------------------------------- the map


#: A dense probe of the unit interval. Any non-decreasing map stays
#: non-decreasing on it, and any map that dips somewhere a real probability
#: can land will dip here.
PROBE = np.concatenate([
    np.array([EPS, 1e-5, 1e-4, 1e-3]),
    np.linspace(0.001, 0.999, 1999),
    np.array([1 - 1e-3, 1 - 1e-4, 1 - 1e-5, 1 - EPS]),
])


@dataclass(frozen=True)
class MonotoneCalibrator:
    """A calibration map that has been proved non-decreasing.

    The wrapped object is `player_participation_lgbm.Calibrator`; nothing
    about the arithmetic is re-implemented here. What this type adds is the
    proof, because a map that dips anywhere would let the calibrated
    probability at a higher threshold exceed a lower one.
    """
    stat: str
    inner: pp.Calibrator
    probe_max_decrease: float

    @property
    def method(self) -> str:
        return self.inner.method

    def apply(self, p: np.ndarray) -> np.ndarray:
        return self.inner.apply(p)

    def to_json(self) -> Dict[str, Any]:
        return {"stat": self.stat, "method": self.method, "params": _jsonable(self.inner.params),
                "non_decreasing": True, "probe_max_decrease": self.probe_max_decrease,
                "probe_points": int(len(PROBE))}


def _jsonable(params: Mapping[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in params.items():
        out[k] = [float(x) for x in v] if isinstance(v, (list, tuple, np.ndarray)) else v
    return out


def probe_max_decrease(calibrator: pp.Calibrator) -> float:
    """The largest fall of the map over the probe. 0.0 for a non-decreasing map."""
    q = np.asarray(calibrator.apply(PROBE), dtype=float)
    return float(max(0.0, -np.diff(q).min())) if len(q) > 1 else 0.0


def assert_non_decreasing(calibrator: pp.Calibrator, tolerance: float = 0.0) -> float:
    """Refuse a map that falls anywhere a probability can land.

    This is the whole monotonicity argument for the calibrated model, so it
    is measured rather than reasoned about: a Platt fit with a negative slope
    or a hand-edited isotonic table would pass every other check in this
    module and silently produce contradictory probabilities.
    """
    worst = probe_max_decrease(calibrator)
    if worst > tolerance:
        raise CalibrationError(
            f"{calibrator.method} calibration map falls by {worst:.3g} on the probe; "
            "a falling map lets a higher threshold carry a higher probability")
    return worst


def monotone(stat: str, calibrator: pp.Calibrator) -> MonotoneCalibrator:
    return MonotoneCalibrator(stat, calibrator, assert_non_decreasing(calibrator))


def fit_map(method: str, p: np.ndarray, y: np.ndarray, config: "Config") -> pp.Calibrator:
    return pp.fit_calibrator(method, np.asarray(p, dtype=float), np.asarray(y, dtype=float),
                             pp.Config(baseline=config.baseline, platt_l2=config.platt_l2))


# ------------------------------------------------------- the per-threshold alternative


def per_threshold_crossings(rows: tp.Rows, raw: np.ndarray, config: "Config") -> Dict[str, Any]:
    """How many contradictions independent per-threshold calibrators create.

    Fitted and applied in-sample, which is the most favourable case for them:
    a crossing counted here is not a sampling accident that more data would
    remove, it is the shape of the thing. This exists so the single-map
    design is justified by a measurement.
    """
    thresholds = np.array(sorted(set(rows.thresholds.tolist())), dtype=float)
    if len(thresholds) < 2:
        return {"thresholds": len(thresholds), "comparable_steps": 0, "crossings": 0,
                "player_games": 0, "crossing_player_games": 0, "max_increase": 0.0}
    maps: Dict[float, pp.Calibrator] = {}
    for t in thresholds:
        mask = rows.thresholds == t
        if len(set(rows.y[mask].tolist())) < 2:
            continue
        maps[float(t)] = fit_map("platt", raw[mask], rows.y[mask], config)
    # Per player-game, the calibrated curve across the thresholds that have a map.
    curves: Dict[str, Dict[float, float]] = defaultdict(dict)
    for idx, key in enumerate(rows.item_keys):
        t = float(rows.thresholds[idx])
        if t in maps:
            curves[key][t] = float(maps[t].apply(np.array([raw[idx]]))[0])
    steps = crossings = bad = 0
    worst = 0.0
    for key, curve in curves.items():
        ordered = [curve[t] for t in sorted(curve)]
        diffs = np.diff(np.array(ordered)) if len(ordered) > 1 else np.zeros(0)
        steps += len(diffs)
        rises = diffs > 0
        crossings += int(rises.sum())
        if rises.any():
            bad += 1
            worst = max(worst, float(diffs.max()))
    return {"method": "independent platt per threshold, fitted and applied in-sample",
            "thresholds_with_a_map": len(maps), "thresholds": len(thresholds),
            "comparable_steps": steps, "crossings": crossings,
            "player_games": len(curves), "crossing_player_games": bad,
            "max_increase": worst,
            "verdict": "rejected: independent per-threshold maps contradict each other"
                       if crossings else "no crossing measured on this sample"}


# --------------------------------------------------------------------- config


@dataclass(frozen=True)
class Config:
    baseline: pb.Config = field(default_factory=pb.Config)
    #: The last days of the training split, used to choose the method.
    inner_holdout_days: int = 60
    #: Forward-chaining warm-up before the first out-of-fold month.
    min_history_days: int = 60
    #: Fraction of the validation span that fits the secondary protocol.
    validation_fit_fraction: float = 0.5
    platt_l2: float = 1e-3
    calibration_bins: int = 10
    bootstrap_reps: int = 1000
    seed: int = 8032
    probability_model: "tp.Config" = field(default_factory=tp.Config)
    primary_arm: str = "no_minutes_all_train"
    comparator_arm: str = "full_oof_cohort"

    @property
    def embargo(self) -> dt.timedelta:
        return dt.timedelta(days=self.baseline.embargo_days)


# --------------------------------------------------------------------- guards


def forbid_test_items(items: Sequence[pb.Item], config: Config) -> None:
    """The test split must not reach a calibration fit or a calibration metric."""
    _, validation_end = config.baseline.boundaries
    late = [i.key for i in items if i.sample.start >= validation_end]
    if late:
        raise pf.LeakageError(
            f"{len(late)} test-split player-games reached calibration (first {late[0]}); "
            "the test split is reserved for independent evaluation")


def assert_one_fold_per_player_game(assignment: Mapping[str, str]) -> None:
    """A player-game is one observation; its threshold rows share a fold.

    `assignment` maps a row index key to its fold, built from the row's own
    player-game. Any player-game with two folds would mean a threshold row
    was scored by a model that had already seen the same player-game.
    """
    seen: Dict[str, str] = {}
    for key, fold in assignment.items():
        if seen.setdefault(key, fold) != fold:
            raise pf.LeakageError(f"player-game {key} spans folds {seen[key]} and {fold}")


def assert_disjoint_player_games(fit: Sequence[str], measure: Sequence[str]) -> None:
    shared = set(fit) & set(measure)
    if shared:
        raise pf.LeakageError(
            f"{len(shared)} player-games appear in both the calibration fit and its measurement")


# --------------------------------------------------------------- out-of-fold training


@dataclass
class OutOfFold:
    """Out-of-fold raw probabilities for training player-games."""
    stat: str
    arm: str
    item_keys: Tuple[str, ...]
    folds: Tuple[str, ...]
    raw: np.ndarray
    y: np.ndarray
    thresholds: np.ndarray
    game_ids: Tuple[str, ...]
    fold_report: List[Dict[str, Any]]

    def __len__(self) -> int:
        return len(self.y)

    @property
    def player_games(self) -> int:
        return len(set(self.item_keys))


def out_of_fold(items: Sequence[pb.Item], stat: str, arm: str, grid: Sequence[float],
                extras: Dict[str, Dict[str, Any]], params: Dict[str, Any], rounds: int,
                config: Config, fit_fn: Optional[Callable] = None) -> OutOfFold:
    """Monthly forward-chaining raw probabilities for the training split.

    The scheme is 8C.3's, applied to long-format rows: each calendar month is
    scored by a model fitted only on training player-games that started more
    than the embargo before that month. A player-game's threshold rows all
    sit in the month of their shared start, so the model that scores them has
    never seen any of them.
    """
    fit_fn = fit_fn or tp.fit
    train_end, _ = config.baseline.boundaries
    if any(i.sample.start >= train_end for i in items):
        raise pf.LeakageError("out-of-fold calibration data is for training player-games only")
    forbid_test_items(items, config)
    if not items:
        raise ValueError("no training player-games")

    first = min(i.sample.start for i in items)
    fold = ps.month_start(first + dt.timedelta(days=config.min_history_days))
    last = max(i.sample.start for i in items)
    chunks: List[tp.Rows] = []
    fold_names: List[str] = []
    assignment: Dict[str, str] = {}
    report: List[Dict[str, Any]] = []

    while fold <= last:
        end = ps.next_month(fold)
        scored = [i for i in items if fold <= i.sample.start < end]
        fit_items = [i for i in items if i.sample.start < fold - config.embargo]
        if scored and fit_items:
            fit_rows = tp.build_rows(fit_items, stat, arm, grid, extras)
            if len(set(fit_rows.y.tolist())) == 2:
                model, _ = fit_fn(fit_rows, params, rounds)
                scored_rows = tp.build_rows(scored, stat, arm, grid, extras)
                chunks.append(scored_rows)
                p = model.predict(scored_rows)
                fold_names.extend([fold.isoformat()] * len(scored_rows))
                for key in scored_rows.item_keys:
                    assignment[key] = fold.isoformat()
                report.append({
                    "fold": fold.isoformat(),
                    "fit_player_games": fit_rows.player_games, "fit_rows": len(fit_rows),
                    "fit_last_start": max(i.sample.start for i in fit_items).isoformat(),
                    "scored_player_games": scored_rows.player_games,
                    "scored_rows": len(scored_rows),
                    "raw": p,
                })
        fold = end

    if not report:
        raise ValueError(f"{stat}/{arm}: no out-of-fold month could be scored")
    assert_one_fold_per_player_game(assignment)
    raw = np.concatenate([r.pop("raw") for r in report])
    return OutOfFold(
        stat=stat, arm=arm,
        item_keys=tuple(k for c in chunks for k in c.item_keys),
        folds=tuple(fold_names), raw=raw,
        y=np.concatenate([c.y for c in chunks]),
        thresholds=np.concatenate([c.thresholds for c in chunks]),
        game_ids=tuple(g for c in chunks for g in c.game_ids),
        fold_report=report)


# --------------------------------------------------------------------- selection


def choose_method(oof: OutOfFold, starts: Mapping[str, dt.datetime],
                  config: Config) -> Dict[str, Any]:
    """Pick the family on training rows alone: fit early, score the inner holdout.

    No validation row is read. The inner holdout is the last
    `inner_holdout_days` of the training split, separated from the fit rows
    by the embargo, so the method is not chosen on data the maps were fitted
    on either.
    """
    train_end, _ = config.baseline.boundaries
    inner_end = train_end - dt.timedelta(days=config.inner_holdout_days)
    row_start = np.array([starts[k] for k in oof.item_keys])
    fit_mask = row_start < inner_end
    hold_mask = row_start >= inner_end + config.embargo
    assert_disjoint_player_games(
        [k for k, m in zip(oof.item_keys, fit_mask) if m],
        [k for k, m in zip(oof.item_keys, hold_mask) if m])

    selection: Dict[str, Any] = {}
    if fit_mask.any() and hold_mask.any():
        for method in METHODS:
            c = fit_map(method, oof.raw[fit_mask], oof.y[fit_mask], config)
            assert_non_decreasing(c)
            q = c.apply(oof.raw[hold_mask])
            selection[method] = {
                "log_loss": tp.log_loss(oof.y[hold_mask], q),
                "brier": tp.brier(oof.y[hold_mask], q),
                "ece": pb.calibration(oof.y[hold_mask], q, config.calibration_bins)["ece"],
            }
        chosen = min(METHODS, key=lambda m: (round(selection[m]["log_loss"], 12), METHODS.index(m)))
    else:
        chosen = "none"
    return {
        "criterion": "lowest log loss on the training inner holdout; ties to the simpler method",
        "inner_holdout_days": config.inner_holdout_days,
        "fit_rows": int(fit_mask.sum()),
        "fit_player_games": len({k for k, m in zip(oof.item_keys, fit_mask) if m}),
        "holdout_rows": int(hold_mask.sum()),
        "holdout_player_games": len({k for k, m in zip(oof.item_keys, hold_mask) if m}),
        "candidates": selection,
        "chosen": chosen,
        "reads_validation": False,
    }


def fit_from_out_of_fold(oof: OutOfFold, method: str, config: Config) -> MonotoneCalibrator:
    """The final map, refitted on every out-of-fold training row."""
    return monotone(oof.stat, fit_map(method, oof.raw, oof.y, config))


# ------------------------------------------------------- secondary: early/late validation


def split_by_time(items: Sequence[pb.Item], config: Config) -> Dict[str, List[pb.Item]]:
    """Validation split in two along its own span, with the embargo between."""
    if not items:
        return {"fit": [], "measure": []}
    starts = sorted(i.sample.start for i in items)
    cut = starts[0] + (starts[-1] - starts[0]) * config.validation_fit_fraction
    fit = [i for i in items if i.sample.start < cut]
    measure = [i for i in items if i.sample.start >= cut + config.embargo]
    return {"fit": fit, "measure": measure, "cut": cut}


# --------------------------------------------------------------------- evaluation


def reliability(y: np.ndarray, p: np.ndarray, bins: int) -> Dict[str, Any]:
    """Observed rate against mean prediction per bin, with the counts.

    A bin's count is the whole point: a 0.9 bin holding eleven rows says
    nothing, and a reliability table without counts invites reading it as if
    it did.
    """
    table = pb.calibration(np.asarray(y, dtype=float), np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS), bins)
    for row in table["bins"]:
        row["gap"] = row["observed_rate"] - row["mean_predicted"]
    return table


def metrics(y: np.ndarray, p: np.ndarray, bins: int) -> Dict[str, Any]:
    if not len(y):
        return {"n": 0, "log_loss": None, "brier": None, "ece": None}
    q = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return {"n": int(len(y)), "log_loss": tp.log_loss(y, q), "brier": tp.brier(y, q),
            "ece": pb.calibration(np.asarray(y, dtype=float), q, bins)["ece"],
            "base_rate": float(np.mean(y)), "mean_predicted": float(np.mean(q))}


def before_after(y: np.ndarray, raw: np.ndarray, calibrated: np.ndarray,
                 bins: int) -> Dict[str, Any]:
    before, after = metrics(y, raw, bins), metrics(y, calibrated, bins)
    return {
        "before": before, "after": after,
        "delta": {k: (None if before[k] is None or after[k] is None else after[k] - before[k])
                  for k in ("log_loss", "brier", "ece")},
        "reliability_before": reliability(y, raw, bins),
        "reliability_after": reliability(y, calibrated, bins),
    }


def by_threshold(thresholds: np.ndarray, y: np.ndarray, raw: np.ndarray,
                 calibrated: np.ndarray, bins: int) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for t in sorted(set(np.asarray(thresholds, dtype=float).tolist())):
        mask = np.asarray(thresholds, dtype=float) == t
        out[f"{t}"] = {"before": metrics(y[mask], raw[mask], bins),
                       "after": metrics(y[mask], calibrated[mask], bins)}
    return out


def monotonicity_after(model: tp.ProbabilityModel, calibrator: MonotoneCalibrator,
                       items: Sequence[pb.Item], stat: str, grid: Sequence[float],
                       extras: Dict[str, Dict[str, Any]], tolerance: float = 0.0) -> Dict[str, Any]:
    """Walk every real grid on the calibrated composite and count any rise.

    The composite is non-increasing by the argument in this module's docstring
    and by `assert_non_decreasing`. This measures it anyway, on the same
    player-games and grids WP-F.2B.1 audited, because a declaration is not a
    measurement.
    """
    if len(grid) < 2:
        return {"player_games": len(items), "steps": 0, "violations": 0, "monotone": True,
                "max_increase": 0.0, "tolerance": tolerance, "calibrated": True}
    steps = violations = bad = 0
    worst = 0.0
    for item in items:
        context = tp.row_context(item, stat, extras.get(item.key, {}))
        X = np.array([[{**context, **tp.row_threshold(context, item, stat, t)}[n] for n in model.names]
                      for t in grid], dtype=float)
        q = calibrator.apply(model.predict_matrix(X))
        diffs = np.diff(q)
        rises = diffs > tolerance
        steps += len(diffs)
        violations += int(rises.sum())
        if rises.any():
            bad += 1
            worst = max(worst, float(diffs.max()))
    return {"player_games": len(items), "grid": list(grid), "steps": steps,
            "violations": violations, "violating_player_games": bad, "max_increase": worst,
            "tolerance": tolerance, "monotone": violations == 0, "calibrated": True}


# --------------------------------------------------------------- prediction contract


#: A threshold is part of the question, so it is carried as an exact decimal
#: string. `27.5` and `27.50` are one threshold; `27.5` and `28.5` are two
#: different questions and must never collide in a key.
def threshold_key(threshold: float) -> str:
    scaled = round(float(threshold) * 100)
    if abs(float(threshold) * 100 - scaled) > 1e-6:
        raise ValueError(f"threshold {threshold} is finer than a cent")
    return f"{scaled // 100}.{scaled % 100:02d}"


@dataclass(frozen=True)
class CalibratedPrediction:
    """One calibrated OVER probability, bound to one exact threshold.

    `probability_over` answers *this* threshold and no other. A moved line is
    a different question, which is why the threshold is part of the identity
    rather than context beside it.

    There is deliberately no `validated` field. A boolean written by the
    producer of a record cannot be evidence about that record, and
    `forecastSignal` already treats an unvalidated projection as having no
    direction. What this type carries instead is `evaluation_reference`: the
    name of the independent evaluation that would make it releasable, and
    `independently_evaluated`, which is False until WP-F.3 says otherwise.
    """
    athlete_id: str
    game_id: str
    stat: str
    threshold: float
    probability_over: float
    model_id: str
    model_version: str
    calibrator_id: str
    calibration_method: str
    training_cutoff_utc: str
    issued_at_utc: str
    calibration_provenance: Dict[str, Any]
    evaluation_reference: str = EVALUATION_REFERENCE
    independently_evaluated: bool = INDEPENDENTLY_EVALUATED
    label: str = LABEL
    #: Independently generated by the 8C conditional stat model, never derived
    #: from `probability_over`. None when no such projection exists.
    expected_value: Optional[float] = None
    expected_value_source: Optional[str] = None
    provider: str = "courtgeek_research"

    @property
    def identity(self) -> Tuple[str, str, str, str]:
        """What the record answers. Never includes the model or the provider."""
        return (self.athlete_id, self.game_id, self.stat, threshold_key(self.threshold))

    @property
    def origin(self) -> Tuple[str, str, str, str]:
        """Who answered it. Two origins for one identity is an ambiguity."""
        return (self.provider, self.model_id, self.model_version, self.calibrator_id)

    def to_json(self) -> Dict[str, Any]:
        out = asdict(self)
        out["threshold"] = threshold_key(self.threshold)
        out["threshold_value"] = float(self.threshold)
        out["releasable"] = False
        out["release_blockers"] = release_blockers(self)
        return out


def assert_bounded(prediction: CalibratedPrediction) -> None:
    p = prediction.probability_over
    if not (isinstance(p, float) and np.isfinite(p) and 0.0 < p < 1.0):
        raise ValueError(f"{prediction.identity}: probability {p} is not strictly inside (0, 1)")
    if prediction.expected_value is not None and not np.isfinite(prediction.expected_value):
        raise ValueError(f"{prediction.identity}: expected value is not finite")


def assert_timestamps(prediction: CalibratedPrediction, tipoff_utc: str) -> None:
    """Training cutoff < issuance < tip-off, strictly, with explicit zones.

    A record issued after tip-off is a postdiction, and one whose model saw
    events after its own issuance cannot be a pregame record at all. Both
    fail closed rather than being tolerated.
    """
    cutoff = _parse(prediction.training_cutoff_utc, "training_cutoff_utc")
    issued = _parse(prediction.issued_at_utc, "issued_at_utc")
    tip = _parse(tipoff_utc, "tipoff")
    if not cutoff < issued:
        raise ValueError(f"{prediction.identity}: training cutoff {cutoff} is not before issuance {issued}")
    if not issued < tip:
        raise ValueError(f"{prediction.identity}: issued {issued} at or after tip-off {tip}")


def _parse(value: Any, field_name: str) -> dt.datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} is missing")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field_name} is not an ISO-8601 instant: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field_name} has no timezone: {value!r}")
    return parsed.astimezone(dt.timezone.utc)


def release_blockers(prediction: CalibratedPrediction) -> List[str]:
    """Why this record may not be released. Empty would mean releasable."""
    blockers: List[str] = []
    if prediction.label == LABEL:
        blockers.append("research_only")
    if not prediction.independently_evaluated:
        blockers.append("no_independent_evaluation")
    if prediction.evaluation_reference == EVALUATION_REFERENCE:
        blockers.append("evaluation_pending_wp_f3")
    return sorted(set(blockers))


def select_unique(predictions: Sequence[CalibratedPrediction]) -> Dict[Tuple[str, str, str, str],
                                                                      CalibratedPrediction]:
    """One record per player-game-stat-threshold, or an error.

    When two model versions, calibrators or providers answer the same
    question, there is no safe default: "the newest" silently prefers a model
    nobody chose, and "the first" depends on iteration order. The ambiguity
    is raised so a caller has to declare a precedence.
    """
    chosen: Dict[Tuple[str, str, str, str], CalibratedPrediction] = {}
    for prediction in predictions:
        assert_bounded(prediction)
        key = prediction.identity
        held = chosen.get(key)
        if held is None:
            chosen[key] = prediction
            continue
        if held.origin != prediction.origin:
            raise AmbiguousPrediction(
                f"{key} answered by {held.origin} and {prediction.origin}; "
                "declare a precedence rather than picking one silently")
        if held.to_json() != prediction.to_json():
            raise AmbiguousPrediction(f"{key} has two different records from one origin {held.origin}")
    return chosen


def build_predictions(items: Sequence[pb.Item], stat: str, grid: Sequence[float],
                      probabilities: Mapping[Tuple[str, str], Sequence[float]],
                      *, model_id: str, model_version: str, calibrator_id: str,
                      calibration_method: str, training_cutoff_utc: str, issued_at_utc: str,
                      provenance: Mapping[str, Any],
                      expected_values: Optional[Mapping[str, float]] = None,
                      expected_value_source: Optional[str] = None) -> List[CalibratedPrediction]:
    """The contract rows for one statistic. Bounds and identity are checked here."""
    expected_values = expected_values or {}
    out: List[CalibratedPrediction] = []
    for item in items:
        key = (item.sample.game_id, item.sample.athlete_id)
        row = probabilities.get(key)
        if row is None:
            continue
        if len(row) != len(grid):
            raise ValueError(f"{key}: {len(row)} probabilities for {len(grid)} thresholds")
        for threshold, p in zip(grid, row):
            prediction = CalibratedPrediction(
                athlete_id=item.sample.athlete_id, game_id=item.sample.game_id,
                stat=stat, threshold=float(threshold), probability_over=float(p),
                model_id=model_id, model_version=model_version,
                calibrator_id=calibrator_id, calibration_method=calibration_method,
                training_cutoff_utc=training_cutoff_utc, issued_at_utc=issued_at_utc,
                calibration_provenance=dict(provenance),
                expected_value=expected_values.get(item.key),
                expected_value_source=expected_value_source if item.key in expected_values else None)
            assert_bounded(prediction)
            out.append(prediction)
    select_unique(out)
    return out


def calibrator_id(stat: str, calibrator: MonotoneCalibrator, protocol_digest: str) -> str:
    """A name that changes whenever the map or the protocol changes."""
    payload = json.dumps({"stat": stat, "map": calibrator.to_json(), "protocol": protocol_digest},
                         sort_keys=True, separators=(",", ":"))
    return f"{VERSION}:{calibrator.method}:{hashlib.sha256(payload.encode()).hexdigest()[:12]}"


# --------------------------------------------------------------------- manifest


def manifest(protocol: Mapping[str, Any], provenance: Mapping[str, Any],
             targets: Mapping[str, Any], test_key_digests: Mapping[str, str],
             config: Config) -> Dict[str, Any]:
    return {
        "version": VERSION,
        "label": LABEL,
        "calibrated": True,
        "independently_evaluated": INDEPENDENTLY_EVALUATED,
        "evaluation_reference": EVALUATION_REFERENCE,
        "not_validated": (
            "Calibrated on a documented chronological protocol. A calibrated probability is not a "
            "validated one: the validation split already informed WP-F.2B.1 model selection, so no "
            "metric here is independent evidence of performance. Independent evaluation is WP-F.3. "
            "Nothing may be published or shown as a direction."),
        "protocol": dict(protocol),
        "protocol_sha256": protocol_sha256(protocol),
        "provenance": dict(provenance),
        "config": json.loads(json.dumps(asdict(config), default=str)),
        "targets": dict(targets),
        "test_keys_sha256": dict(test_key_digests),
        "test_evaluated": False,
        "test_calibrated": False,
    }
