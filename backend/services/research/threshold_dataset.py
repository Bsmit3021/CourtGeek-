"""WP-F.2A: labelled threshold-crossing samples for PTS, REB and AST.

RESEARCH_ONLY and provisional. **Nothing here is validated, calibrated or
published**, and no probability is estimated: this module only turns the
existing Step 8B samples into (row, threshold) -> OVER/UNDER labels so that
WP-F.2B has something leakage-safe to fit against.

What is reused rather than rebuilt
----------------------------------
Every sample, feature, exclusion and split comes from the established
pipeline, so the D2, Olbrich and provider-inconsistency rules, the feature
cutoff rule and the banned-field check all apply unchanged:

- `player_eligibility` decides which rows exist and which are excluded. A DNP
  is already excluded from the value targets there, so a missed game can
  never enter this dataset as a zero-point performance — that is a rule of
  the pipeline, not a convention of this file, and `assert_no_dnp` re-checks
  it rather than trusting it.
- `player_features` supplies each row's pregame feature window and its
  `cutoff`, and `chronological_split` supplies train/validation/test with the
  project's embargo.
- `player_baselines.Item` and `player_baselines.eligible` decide which rows
  are usable for a given statistic, on exactly the samples the 8B and 8C
  models were scored on.

Thresholds
----------
Research thresholds, **not sportsbook lines**. No market data is read, and no
historical line is reconstructed; `source` says `research_grid` on every row
so a downstream reader cannot mistake one for a price.

The grid is half-points only (x.5). That is deliberate: a half-point cannot
be equalled by an integer box-score value, so every eligible row is strictly
OVER or strictly UNDER and this first experiment carries no push rule. A
whole-number threshold would need one, and a push is neither outcome.

The grid's range is taken from the **training split's observed values alone**
— a quantile band, so one outlier game cannot stretch it. Validation and test
outcomes are never read while choosing it. `build` raises if asked to derive
a grid from anything but the training rows.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.services.data import player_eligibility as pe
from backend.services.research import player_baselines as pb

VERSION = "threshold-dataset-f2a.1"
LABEL = "RESEARCH_ONLY"
#: PTS, REB and AST are independent targets; minutes is a feature, not a target.
TARGETS: Tuple[str, ...] = ("pts", "reb", "ast")
#: Written on every row so a reader cannot mistake a research grid for a price.
THRESHOLD_SOURCE = "research_grid"

OVER = "over"
UNDER = "under"


@dataclass(frozen=True)
class Config:
    """Split boundaries default to the ones 8B and 8C were built on."""
    train_end: str = "2026-01-01T12:00:00+00:00"
    validation_end: str = "2026-04-13T12:00:00+00:00"
    embargo_days: int = 1
    #: Quantiles of the TRAINING observed values that bound the grid.
    grid_low_quantile: float = 0.05
    grid_high_quantile: float = 0.95
    #: Spacing between half-points. 1.0 gives 0.5, 1.5, 2.5, ...
    grid_step: float = 1.0
    #: A threshold with fewer eligible rows than this is reported as thin.
    min_rows_per_threshold: int = 200
    #: A threshold whose outcomes are more lopsided than this is reported too.
    max_class_imbalance: float = 0.95

    def baselines_config(self) -> pb.Config:
        return pb.Config(train_end=self.train_end, validation_end=self.validation_end,
                         embargo_days=self.embargo_days)


@dataclass(frozen=True)
class LabelledRow:
    """One (player-game, threshold) pair and its realised outcome."""
    game_id: str
    athlete_id: str
    stat: str
    threshold: float
    outcome: str
    observed: float
    #: Tip-off, and the moment features stop. `cutoff <= start` always.
    start: str
    cutoff: str
    split: str
    threshold_source: str = THRESHOLD_SOURCE

    @property
    def key(self) -> str:
        return f"{self.game_id}:{self.athlete_id}:{self.stat}:{self.threshold}"


def is_half_point(threshold: float) -> bool:
    """True for x.5 exactly. Compared on halves to avoid float drift."""
    doubled = threshold * 2
    return math.isfinite(doubled) and abs(doubled - round(doubled)) < 1e-9 and round(doubled) % 2 == 1


def label_outcome(observed: float, threshold: float) -> str:
    """OVER if observed > threshold, UNDER if below.

    A value exactly on the threshold is a push and has no outcome. It cannot
    arise on a half-point grid with integer box scores, so it raises rather
    than being silently folded into either side.
    """
    if not is_half_point(threshold):
        raise ValueError(f"threshold {threshold} is not a half-point; this experiment has no push rule")
    if observed > threshold:
        return OVER
    if observed < threshold:
        return UNDER
    raise ValueError(f"observed {observed} equals threshold {threshold}: a push, which has no outcome")


def quantile(sorted_values: Sequence[float], q: float) -> float:
    """Nearest-rank quantile. No numpy dependency for three numbers."""
    if not sorted_values:
        raise ValueError("no values")
    if not 0.0 <= q <= 1.0:
        raise ValueError(f"quantile {q} out of range")
    index = min(len(sorted_values) - 1, max(0, int(math.ceil(q * len(sorted_values)) - 1)))
    return float(sorted_values[index])


def half_point_grid(train_values: Sequence[float], config: Config) -> Tuple[float, ...]:
    """The grid for one statistic, from the training split's values only.

    Bounded by quantiles rather than min/max so a single 60-point night does
    not extend the grid into a range with almost no rows in it.
    """
    values = sorted(float(v) for v in train_values if v is not None and math.isfinite(v))
    if not values:
        return ()
    low = quantile(values, config.grid_low_quantile)
    high = quantile(values, config.grid_high_quantile)
    first = math.floor(low) + 0.5
    if first < 0.5:
        first = 0.5
    out: List[float] = []
    step = config.grid_step
    if step <= 0:
        raise ValueError("grid_step must be positive")
    t = first
    while t <= high:
        out.append(round(t, 1))
        t += step
    if not out:
        # A degenerate band — every training value the same, or a range
        # narrower than one step — contains no half-point. Returning nothing
        # would silently drop the statistic, so the band is bracketed by the
        # nearest half-point instead. It still comes only from training
        # values, and a one-sided outcome there is reported as a warning
        # rather than passed off as a usable sample.
        centre = (low + high) / 2
        out.append(round(max(0.5, math.floor(centre) + 0.5), 1))
    return tuple(out)


def assert_no_dnp(items: Sequence[pb.Item], stat: str) -> None:
    """A missed game must never reach a value target as a zero.

    `player_eligibility` already excludes DNP rows from the value targets.
    This re-checks it on the rows actually used, because the cost of that rule
    silently regressing is a dataset that teaches the model a DNP is a
    nought-point game.
    """
    for item in items:
        if item.verdict.observation.did_not_play:
            raise ValueError(f"DNP row {item.key} reached the {stat} dataset")


def eligible_items(items: Sequence[pb.Item], stat: str) -> List[pb.Item]:
    """Rows usable for one statistic, by the pipeline's own rules."""
    return [i for i in items if pb.eligible(i, stat)]


def assert_features_pregame(items: Sequence[pb.Item]) -> None:
    """Every row's feature cutoff must not reach its own game."""
    for item in items:
        sample = item.sample
        if sample.cutoff > sample.start:
            raise ValueError(f"{item.key}: feature cutoff {sample.cutoff} is after tip-off {sample.start}")


@dataclass
class Dataset:
    version: str
    label: str
    config: Dict[str, Any]
    #: stat -> thresholds, derived from the training split only.
    grids: Dict[str, Tuple[float, ...]]
    rows: List[LabelledRow]
    counts: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)

    def keys_digest(self) -> str:
        joined = "|".join(sorted(r.key for r in self.rows))
        return hashlib.sha256(joined.encode()).hexdigest()


def summarise(rows: Sequence[LabelledRow], grids: Dict[str, Tuple[float, ...]],
              config: Config) -> Tuple[Dict[str, Any], List[str]]:
    """Counts by target, threshold and split, and what is too thin to fit."""
    by_split: Counter = Counter(r.split for r in rows)
    by_stat: Counter = Counter(r.stat for r in rows)
    per: Dict[str, Dict[str, Dict[str, Any]]] = {}
    warnings: List[str] = []

    for stat in TARGETS:
        per[stat] = {}
        for threshold in grids.get(stat, ()):  # grid order
            cell: Dict[str, Any] = {}
            for split_name in ("train", "validation", "test"):
                subset = [r for r in rows if r.stat == stat and r.threshold == threshold and r.split == split_name]
                overs = sum(1 for r in subset if r.outcome == OVER)
                cell[split_name] = {"rows": len(subset), "over": overs,
                                    "under": len(subset) - overs,
                                    "over_rate": round(overs / len(subset), 4) if subset else None}
            per[stat][f"{threshold}"] = cell

            train = cell["train"]
            if train["rows"] < config.min_rows_per_threshold:
                warnings.append(
                    f"{stat} {threshold}: only {train['rows']} training rows "
                    f"(< {config.min_rows_per_threshold}); too thin to fit on its own")
            elif train["over_rate"] is not None and (
                    train["over_rate"] > config.max_class_imbalance
                    or train["over_rate"] < 1 - config.max_class_imbalance):
                warnings.append(
                    f"{stat} {threshold}: training outcomes are {train['over_rate']:.1%} over; "
                    "almost one-sided, so a calibration here would be poorly determined")

    counts = {
        "rows_total": len(rows),
        "by_split": dict(by_split),
        "by_stat": dict(by_stat),
        "thresholds_per_stat": {s: len(grids.get(s, ())) for s in TARGETS},
        "per_stat_threshold_split": per,
    }
    return counts, warnings


def build(items: Sequence[pb.Item], config: Config = Config()) -> Dataset:
    """Label every eligible row against every threshold in its statistic's grid.

    The grid is derived inside this function, from the training split only,
    so a caller cannot pass one that was tuned on held-out outcomes.
    """
    parts = pb.split(list(items), config.baselines_config())
    grids: Dict[str, Tuple[float, ...]] = {}
    rows: List[LabelledRow] = []

    for stat in TARGETS:
        train_items = eligible_items(parts["train"], stat)
        assert_no_dnp(train_items, stat)
        assert_features_pregame(train_items)
        # The grid sees training observations and nothing else.
        grids[stat] = half_point_grid([i.y(stat) for i in train_items], config)

        for split_name in ("train", "validation", "test"):
            split_items = eligible_items(parts[split_name], stat)
            assert_no_dnp(split_items, stat)
            assert_features_pregame(split_items)
            for item in split_items:
                observed = item.y(stat)
                for threshold in grids[stat]:
                    rows.append(LabelledRow(
                        game_id=item.sample.game_id,
                        athlete_id=item.sample.athlete_id,
                        stat=stat,
                        threshold=threshold,
                        outcome=label_outcome(observed, threshold),
                        observed=observed,
                        start=item.sample.start.isoformat(),
                        cutoff=item.sample.cutoff.isoformat(),
                        split=split_name,
                    ))

    counts, warnings = summarise(rows, grids, config)
    return Dataset(version=VERSION, label=LABEL, config=asdict(config),
                   grids=grids, rows=rows, counts=counts, warnings=warnings)


def manifest(dataset: Dataset, provenance: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Everything but the rows: safe to write beside them as a record.

    `provenance` pins the exact inputs — the warehouse SHA-256 and the
    identity and digest of every correction spec. Without those two a count
    in this file cannot be reproduced or disputed: the same builder on the
    same code gives different eligibility from a different warehouse, or from
    a checkout whose correction specs are missing.
    """
    return {
        "version": dataset.version,
        "label": dataset.label,
        "provenance": provenance or {},
        "threshold_source": THRESHOLD_SOURCE,
        "not_validated": (
            "Labelled samples only. No probability is estimated here, nothing is "
            "calibrated, and no accuracy is claimed."
        ),
        "config": dataset.config,
        "grids": {k: list(v) for k, v in dataset.grids.items()},
        "counts": dataset.counts,
        "warnings": dataset.warnings,
        "keys_sha256": dataset.keys_digest(),
    }
