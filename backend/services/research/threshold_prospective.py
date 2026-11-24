"""WP-F.3B: prospective threshold-probability capture and scoring. RESEARCH_ONLY.

WP-F.3 measured the frozen LightGBM threshold models on a chronological holdout
and returned PASS for PTS, REB and AST. A PASS there authorised exactly one
thing: entry into prospective validation. It did not authorise publication, an
Action Pill, or a public probability, and this module does not either. What it
adds is the ability to write a threshold probability down *before* tip-off and
score it afterwards, which is the only kind of evidence a public forecast could
ever rest on.

Nothing here rebuilds the pregame pipeline. The snapshot store, the immutable
pregame record, the frozen-artifact verification, the strict timing rule, the
24-hour outcome settlement and the game-clustered paired bootstrap already
exist (`pregame_snapshots`, `pregame_inference`, `prospective_protocol`,
`research_prospective_outcomes`, `research_prospective_score`). This module
supplies the three things they do not have:

  1. a versioned ``threshold_probabilities`` block for the pregame record,
     carrying one row per (statistic, threshold) with both sides of the event
     and the provenance needed to prove it was issued before the game;
  2. a protocol of its own (``threshold-prospective-protocol-1``), which leaves
     ``prospective-protocol-1`` untouched and intact -- that protocol governs
     the 8C-vs-8B pipeline comparison and says, in its own rules, that a
     changed endpoint ends it. Adding thresholds to it would therefore void it,
     so thresholds get a new document and a window of their own;
  3. the acceptance criteria WP-F.3 proved were missing.

On that last point, plainly: WP-F.3's criteria gated *aggregate* calibration
error only. PTS passed with an aggregate ECE of 0.0221 while its own 7.5 line
sat at 0.0526 and eleven thresholds from 3.5 to 13.5 exceeded the project's
0.03 limit; four qualified PTS subgroups exceeded it too, as did two REB and
two AST subgroups. Those are the lines a reader would actually care about. So
this protocol predeclares per-threshold and per-subgroup calibration gates
alongside the aggregate one, before any prospective outcome exists. WP-F.3's
verdicts are preserved unchanged and are not re-scored: a criterion rewritten
after seeing results is worth nothing, which is the whole reason this one is
written before.

Conditional semantics are preserved end to end. Every probability here is
P(stat > threshold | the player plays). The training rows excluded DNPs, so the
model has never seen a missed game, and a DNP is therefore an *excluded*
outcome -- never an UNDER, never a zero-stat result. The participation
probability travels alongside, unmultiplied, because no unconditional
threshold form has been validated.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from backend.services.data import player_features as pf
from backend.services.research import player_baselines as pb
from backend.services.research import player_minutes_lgbm as pm
from backend.services.research import prospective_protocol as pr
from backend.services.research import threshold_calibration as tc
from backend.services.research import threshold_dataset as td
from backend.services.research import threshold_evaluation as te
from backend.services.research import threshold_probability as tp

VERSION = "threshold-prospective-f3b.1"
PROTOCOL_VERSION = "threshold-prospective-protocol-1"
BLOCK_SCHEMA = "pregame-threshold-probabilities-1"
#: One row per completed analysis, appended in the research store, never rewritten.
ANALYSIS_LEDGER_SCHEMA = "threshold-analysis-ledger-1"
LABEL = "RESEARCH_ONLY"
TARGETS = tp.TARGETS
PRIMARY_ARM = te.PRIMARY_ARM
CALIBRATION_METHOD = te.CALIBRATION_METHOD
RESULT_KIND = "prospective_pregame_issued"

#: The window names, leads and tolerance are the existing ones. T-90 decides;
#: T-30 is reported separately and never pooled with it (see `assert_windows_not_pooled`).
WINDOWS = pr.WINDOWS
PRIMARY_WINDOW = pr.PRIMARY_WINDOW

VERDICTS = te.VERDICTS
OUTCOMES = ("over", "under", "excluded_dnp", "excluded_push", "unknown", "pending", "excluded_postponed")
SCORED_OUTCOMES = ("over", "under")


class FreezeViolation(ValueError):
    """The frozen contract and the artifact in hand disagree."""


class Ineligible(ValueError):
    """A threshold this model may not answer."""


class Retrospective(ValueError):
    """Something that was not, or cannot be shown to have been, issued before tip-off."""


class AmbiguousPrediction(ValueError):
    """Two rows claim the same (athlete, game, statistic, threshold)."""


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def sha256(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def parse(ts: str) -> dt.datetime:
    return pr.parse(ts)


# --------------------------------------------------------------- serving eligibility


#: Owner-directed (WP-F.3B requirement 4): kept in private prospective evaluation,
#: quarantined from public serving eligibility until independently cleared.
DIRECTED_QUARANTINE: Dict[str, Tuple[float, ...]] = {"pts": (6.5, 7.5, 8.5, 9.5, 10.5)}

#: Measured on WP-F.3's independent holdout: thresholds whose own calibration error
#: exceeded the project's 0.03 limit. The directed band is a subset of the PTS list.
#: Quarantining the remainder as well is the conservative reading of "reject
#: unsupported thresholds": 3.5 at 0.0337 and 13.5 at 0.0344 are above the same
#: limit as 6.5 at 0.0433, and nothing distinguishes them but where the band was drawn.
MEASURED_ECE_EXCEEDANCE: Dict[str, Tuple[float, ...]] = {
    "pts": (3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5),
    "reb": (),
    "ast": (),
}


def public_quarantine(stat: str) -> Tuple[float, ...]:
    """Thresholds ineligible for public serving. Research evaluation still covers them."""
    directed = set(DIRECTED_QUARANTINE.get(stat, ()))
    measured = set(MEASURED_ECE_EXCEEDANCE.get(stat, ()))
    return tuple(sorted(directed | measured))


def threshold_key(threshold: float) -> str:
    """The exact-threshold identity used for de-duplication; two-decimal, never rounded away."""
    return tc.threshold_key(threshold)


def eligibility(freeze: Mapping[str, Any], stat: str, threshold: float) -> Dict[str, Any]:
    """Whether this threshold may be evaluated at all, and separately whether it could ever be served.

    The default on every unknown is refusal. A threshold outside the frozen grid
    is rejected rather than extrapolated: the grid's ends are where the training
    quantiles ran out, not where the model's knowledge ends.
    """
    out: Dict[str, Any] = {"stat": stat, "threshold": float(threshold),
                           "threshold_key": None, "research_eligible": False,
                           "public_serving_eligible": False, "reasons": []}
    grids = freeze.get("threshold_grids") or {}
    if stat not in TARGETS or stat not in grids:
        out["reasons"].append("unknown_statistic")
        return out
    try:
        out["threshold_key"] = threshold_key(threshold)
    except ValueError as exc:
        out["reasons"].append(f"unrepresentable_threshold:{exc}")
        return out
    if not td.is_half_point(float(threshold)):
        # A whole number admits a push (stat == threshold), and no push handling exists
        # anywhere in the pipeline: the label vocabulary has over and under only.
        out["reasons"].append("whole_number_threshold_push_handling_absent")
    grid = {float(t) for t in grids[stat]}
    if float(threshold) not in grid:
        out["reasons"].append("outside_frozen_model_domain")
    supported = {float(t) for t in ((freeze.get("independent_coverage") or {}).get(stat) or {}).get("supported", ())}
    if supported and float(threshold) not in supported:
        out["reasons"].append("unsupported_in_independent_evaluation")
    out["research_eligible"] = not out["reasons"]
    if out["research_eligible"]:
        if float(threshold) in set(public_quarantine(stat)):
            out["reasons"].append("quarantined_from_public_serving")
        else:
            out["public_serving_eligible"] = True
    return out


def require_eligible(freeze: Mapping[str, Any], stat: str, threshold: float) -> Dict[str, Any]:
    e = eligibility(freeze, stat, threshold)
    if not e["research_eligible"]:
        raise Ineligible(f"{stat} {threshold}: " + ", ".join(e["reasons"]))
    return e


# --------------------------------------------------------------------- the freeze


def build_freeze(*, evaluation_freeze: Mapping[str, Any], evaluation_freeze_sha256: str,
                 evaluation_verdicts: Mapping[str, str], independent_coverage: Mapping[str, Any],
                 independent_metrics: Mapping[str, Any], model_paths: Mapping[str, Any],
                 training_cutoff_utc: str, provenance: Mapping[str, Any]) -> Dict[str, Any]:
    """The frozen prospective contract: the same models, re-hashed, plus what F.3 established.

    Everything model-shaped is copied out of WP-F.3's own frozen document rather
    than re-derived, so a drift between the two is a hash mismatch rather than a
    silent difference of opinion.
    """
    for stat in TARGETS:
        if evaluation_verdicts.get(stat) not in VERDICTS:
            raise FreezeViolation(f"missing WP-F.3 verdict for {stat}")
    if evaluation_freeze.get("selection", {}).get("arm") != PRIMARY_ARM:
        raise FreezeViolation("the evaluation freeze does not select the primary arm")
    if evaluation_freeze.get("calibration", {}).get("method") != CALIBRATION_METHOD:
        raise FreezeViolation("the evaluation freeze does not carry the identity calibration method")
    hashes = te.artifact_hashes(model_paths)
    frozen = dict(evaluation_freeze.get("model_artifacts_sha256") or {})
    drift = {s: (frozen.get(s), hashes.get(s)) for s in TARGETS if frozen.get(s) != hashes.get(s)}
    if drift:
        raise FreezeViolation(f"model artifacts differ from the WP-F.3 freeze: {drift}")
    return {
        "version": PROTOCOL_VERSION,
        "module_version": VERSION,
        "label": LABEL,
        "result_kind": RESULT_KIND,
        "prospective": True,
        "frozen_at_stage": "before any prospective threshold probability is issued",
        "selection": {
            "arm": PRIMARY_ARM,
            "calibration_method": CALIBRATION_METHOD,
            "statistics": list(TARGETS),
            "retained_from": "WP-F.3, unchanged",
            "rule": ("no retraining, retuning, recalibration or refitting, during or after the window. "
                     "Any change to a model file, feature definition, grid, correction spec or calibration "
                     "ends this protocol and requires a new version and a new window."),
            "consumed_test_split": ("the WP-F.3 holdout has been observed and is spent; it is never used "
                                    "again for training, tuning, selection or as evidence"),
        },
        "model_artifacts_sha256": hashes,
        "feature_definitions": dict(evaluation_freeze.get("feature_definitions") or {}),
        "hyperparameters": dict(evaluation_freeze.get("hyperparameters") or {}),
        "rounds": dict(evaluation_freeze.get("rounds") or {}),
        "threshold_grids": {s: [float(t) for t in (evaluation_freeze["threshold_grids"][s])] for s in TARGETS},
        "calibration_provenance": dict(evaluation_freeze.get("calibration") or {}),
        "correction_specs": list((evaluation_freeze.get("provenance") or {}).get("correction_specs") or []),
        "training_cutoff_utc": training_cutoff_utc,
        "eligibility_rules": dict(evaluation_freeze.get("eligibility_rules") or {}),
        "baselines": dict(evaluation_freeze.get("baselines") or {}),
        "independent_evaluation": {
            "reference": "WP-F.3 independent chronological holdout",
            "freeze_sha256": evaluation_freeze_sha256,
            "verdicts": {s: evaluation_verdicts[s] for s in TARGETS},
            "verdicts_are_preserved": ("these verdicts are historical fact and are not re-scored here; "
                                       "a prospective result neither confirms nor overturns them"),
            "what_a_pass_authorised": ("entry into prospective validation. NOT publication, NOT an "
                                       "Action Pill, NOT a public probability."),
            "log_loss": {s: (independent_metrics.get(s) or {}).get("log_loss") for s in TARGETS},
            "ece": {s: (independent_metrics.get(s) or {}).get("ece") for s in TARGETS},
            "known_weaknesses": known_weaknesses(),
            "result_kind": te.RESULT_KIND,
            "was_prospective": te.PROSPECTIVE,
        },
        "independent_coverage": {s: {"supported": [float(t) for t in (independent_coverage[s] or {}).get("supported", ())],
                                     "unsupported": list((independent_coverage[s] or {}).get("unsupported", ()))}
                                 for s in TARGETS},
        "public_serving_quarantine": {
            "directed": {s: list(DIRECTED_QUARANTINE.get(s, ())) for s in TARGETS},
            "measured_ece_exceedance": {s: list(MEASURED_ECE_EXCEEDANCE.get(s, ())) for s in TARGETS},
            "effective": {s: list(public_quarantine(s)) for s in TARGETS},
            "effect": ("quarantined thresholds are still issued and scored in private prospective "
                       "evaluation; they are ineligible for public serving until independently cleared"),
        },
        "semantics": semantics(),
        "provenance": dict(provenance),
        "not_validated": ("No probability in this protocol may be published, shown as a direction, or "
                          "used to enable an Action Pill. Publication requires a prospective PASS that "
                          "no window has produced."),
    }


def known_weaknesses() -> Dict[str, Any]:
    """What WP-F.3 measured and its aggregate gate did not catch. Carried so the gates below have a reason."""
    return {
        "pts_threshold_calibration": {
            "finding": ("eleven PTS thresholds (3.5 through 13.5) exceeded ECE 0.03 on the independent "
                        "holdout, peaking at 0.0526 at 7.5 (mean predicted 0.569 against a 0.520 base "
                        "rate), while the aggregate PTS ECE was 0.0221 and passed"),
            "direction": "OVER over-predicted",
            "consequence": "per-threshold ECE is a predeclared gate here, and the band is quarantined from public serving",
        },
        "subgroup_calibration": {
            "pts": {"dnp_l10_4_plus": 0.0424, "dnp_l10_1_3": 0.0373, "minutes_15_24": 0.0354, "threshold_low": 0.0321},
            "reb": {"dnp_l10_4_plus": 0.0377, "dnp_l10_1_3": 0.0314},
            "ast": {"team_changed": 0.0342, "dnp_l10_4_plus": 0.0317},
            "reading": ("REB and AST are not clean either. The shared pattern is availability history: "
                        "players with recent DNPs are the worst-calibrated group in all three "
                        "statistics, which is what a model trained only on played games would be "
                        "expected to get wrong. Qualified-subgroup ECE is a predeclared gate here."),
        },
        "population_drift": {
            "finding": ("the PTS reliability gap reversed sign between validation and the holdout "
                        "(observed above predicted in 9 of 10 bins, then below in 9 of 10)"),
            "consequence": ("evidence that the gap is drift rather than a fixable bias; no correction "
                            "was fitted then and none is fitted here"),
        },
    }


def semantics() -> Dict[str, Any]:
    return {
        "event": "stat > threshold, strictly, on half-point thresholds only",
        "conditioning": ("P(stat > threshold | the player plays). The training rows excluded DNPs, so the "
                         "model has never seen a missed game."),
        "under": "1 - OVER on the same row; not a separate estimate, reported because a reader of an UNDER row is owed it",
        "dnp": ("an excluded outcome. Never an UNDER, never a zero-stat result. A DNP row leaves the "
                "scored population and is counted."),
        "participation_probability": ("carried alongside, unmultiplied. No unconditional "
                                      "(availability-mixed) threshold form has been fitted or validated, "
                                      "so none is recorded."),
        "point_projection": ("the independently generated 8C.2 conditional value may accompany a row; it is "
                             "never derived from the probability, or the two would agree by construction"),
        "research_thresholds": ("a research grid from training quantiles. These are NOT sportsbook lines "
                               "and no row may be presented as one."),
    }


def freeze_sha256(document: Mapping[str, Any]) -> str:
    return sha256(document)


def verify_freeze(document: Mapping[str, Any], expected_digest: str,
                  model_paths: Mapping[str, Any]) -> Dict[str, Any]:
    """Re-hash the models and re-check the selection before any issuance or scoring."""
    digest = freeze_sha256(document)
    if digest != expected_digest:
        raise FreezeViolation(f"freeze digest {digest} does not match the recorded {expected_digest}")
    if document.get("version") != PROTOCOL_VERSION:
        raise FreezeViolation("freeze is not this protocol version")
    sel = document.get("selection") or {}
    if sel.get("arm") != PRIMARY_ARM or sel.get("calibration_method") != CALIBRATION_METHOD:
        raise FreezeViolation("selection changed after the freeze")
    frozen = document.get("model_artifacts_sha256") or {}
    live = te.artifact_hashes(model_paths)
    if set(frozen) != set(live):
        raise FreezeViolation(f"artifact set changed: frozen {sorted(frozen)}, present {sorted(live)}")
    for name, digest_ in sorted(frozen.items()):
        if live[name] != digest_:
            raise FreezeViolation(f"artifact {name} changed on disk")
    verdicts = (document.get("independent_evaluation") or {}).get("verdicts") or {}
    if sorted(verdicts) != sorted(TARGETS):
        raise FreezeViolation("the preserved WP-F.3 verdicts are incomplete")
    return {"freeze_sha256": digest, "artifacts_verified": len(frozen),
            "selection_unchanged": True, "verdicts_preserved": dict(verdicts)}


# --------------------------------------------------------- pregame probability rows


def pregame_matrix(item: pb.Item, stat: str, thresholds: Sequence[float],
                   extra: Optional[Mapping[str, Any]] = None) -> Tuple[Tuple[str, ...], np.ndarray]:
    """The long-format design matrix for one player-game, built with no outcome.

    `threshold_probability.build_rows` needs `item.y(stat)` to label each row, which
    does not exist before a game. The feature construction is the same two functions
    it uses, so the served row is the measured row.
    """
    names = tp.inputs(stat, PRIMARY_ARM)
    td.assert_features_pregame([item])
    context = tp.row_context(item, stat, dict(extra or {}))
    rows = []
    for threshold in thresholds:
        cells = {**context, **tp.row_threshold(context, item, stat, float(threshold))}
        rows.append([cells[n] for n in names])
    return names, np.array(rows, dtype=float).reshape(len(thresholds), len(names))


def assert_non_increasing(thresholds: Sequence[float], probabilities: Sequence[float],
                          tolerance: float = 0.0) -> float:
    """P(stat > t) cannot rise as t rises. Returns the worst increase seen (0.0 when clean)."""
    order = sorted(range(len(thresholds)), key=lambda i: float(thresholds[i]))
    worst = 0.0
    for a, b in zip(order, order[1:]):
        worst = max(worst, float(probabilities[b]) - float(probabilities[a]))
    if worst > tolerance:
        raise FreezeViolation(f"probability rises by {worst} across increasing thresholds")
    return worst


def probabilities(model: tp.ProbabilityModel, item: pb.Item, stat: str,
                  thresholds: Sequence[float], extra: Optional[Mapping[str, Any]] = None,
                  calibrator: Optional[tc.MonotoneCalibrator] = None) -> Dict[str, float]:
    """{threshold_key: OVER probability} for one player-game, monotonicity re-checked per row."""
    if model.stat != stat or model.arm != PRIMARY_ARM:
        raise FreezeViolation(f"model is {model.stat}/{model.arm}, expected {stat}/{PRIMARY_ARM}")
    names, X = pregame_matrix(item, stat, thresholds, extra)
    if tuple(model.names) != tuple(names):
        raise FreezeViolation("model inputs do not match the pregame matrix")
    raw = model.predict_matrix(X)
    p = raw if calibrator is None else np.asarray([calibrator.apply(float(v)) for v in raw], dtype=float)
    assert_non_increasing(thresholds, p)
    return {threshold_key(t): float(v) for t, v in zip(thresholds, p)}


# ------------------------------------------------------------------ the issuer


@dataclass
class Issuer:
    """Prices the frozen grid for one pregame record, reusing that record's own eligibility.

    It never re-derives who is eligible. A player gets threshold probabilities only
    if the record already carries conditional values for him, which means the 8B/8C
    eligibility rules, the feature cutoff, the freshness checks and the quarantine
    all passed in the existing pipeline. Anything else abstains with the record's
    own reasons. That way there is one eligibility decision per player-game, not two
    that could disagree.
    """
    freeze: Mapping[str, Any]
    freeze_digest: str
    models: Mapping[str, Any]
    window: str = PRIMARY_WINDOW
    dry_run: bool = False
    #: Accumulated across the run; the scorer reports it against a limit of zero.
    monotonicity_violations: int = 0

    def grid(self, stat: str) -> Tuple[float, ...]:
        return tuple(float(t) for t in (self.freeze.get("threshold_grids") or {}).get(stat, ()))

    def servable(self, stat: str) -> Tuple[Tuple[float, Dict[str, Any]], ...]:
        return tuple((t, e) for t in self.grid(stat)
                     for e in [eligibility(self.freeze, stat, t)] if e["research_eligible"])

    def block_for(self, record: Mapping[str, Any], history: Any,
                  issued_at_utc: str) -> Optional[Dict[str, Any]]:
        """The `threshold_probabilities` block for an already-built pregame record."""
        from backend.services.research import pregame_inference as pi   # local: no import cycle

        game = record["game"]
        gid = str(game["game_id"])
        tipoff = parse(game["scheduled_tipoff_utc"])
        season_type = game.get("season_type")
        cutoff = parse(record["prediction_cutoff_utc"])
        home, away = game["home_team_id"], game["away_team_id"]
        rows: List[ThresholdRow] = []
        abstentions: List[Dict[str, Any]] = []
        for player in record.get("players") or []:
            aid = str(player["athlete_id"])
            cond = ((player.get("predictions") or {}).get("conditional_on_playing")) or {}
            reasons = list(player.get("abstention_reasons") or [])
            if player.get("status") != "predicted" or not cond:
                abstentions += [{"athlete_id": aid, "stat": stat,
                                 "reasons": reasons or ["conditional_ineligible"]} for stat in TARGETS]
                continue
            team = player["team_id"]
            opp = away if team == home else home
            ids = [history.wh(x) for x in (team, opp, home, away)]
            if any(i is None for i in ids):
                abstentions += [{"athlete_id": aid, "stat": stat,
                                 "reasons": ["team_identity_unmapped"]} for stat in TARGETS]
                continue
            w_team, w_opp, w_home, w_away = ids
            item = pi.assemble(aid, w_team, w_opp, gid, w_home, w_away, tipoff,
                               season_type, history, cutoff)
            for stat in TARGETS:
                model = self.models.get(stat)
                servable = self.servable(stat)
                if model is None or not servable:
                    abstentions.append({"athlete_id": aid, "stat": stat,
                                        "reasons": ["no_frozen_model_or_servable_threshold"]})
                    continue
                thresholds = [t for t, _ in servable]
                try:
                    priced = probabilities(model, item, stat, thresholds)
                except FreezeViolation as exc:
                    self.monotonicity_violations += 1
                    abstentions.append({"athlete_id": aid, "stat": stat,
                                        "reasons": [f"refused:{exc}"]})
                    continue
                digest = (self.freeze.get("model_artifacts_sha256") or {}).get(stat, "")
                for threshold, e in servable:
                    rows.append(ThresholdRow(
                        athlete_id=aid, game_id=gid, stat=stat, threshold=threshold,
                        probability_over=priced[threshold_key(threshold)],
                        model_id=f"threshold-{stat}-{PRIMARY_ARM}", model_version=tp.VERSION,
                        model_sha256=digest, calibration_method=CALIBRATION_METHOD,
                        calibrator_id=f"identity:{stat}",
                        public_serving_eligible=e["public_serving_eligible"],
                        expected_value=cond.get(f"{stat}_conditional"),
                        expected_value_source=("8C.2 conditional point model, independently generated"
                                               if cond.get(f"{stat}_conditional") is not None else None)))
        if not rows and not abstentions:
            return None
        snapshot = record.get("snapshot") or {}
        return build_block(
            rows=rows, freeze=self.freeze, freeze_digest=self.freeze_digest,
            issued_at_utc=issued_at_utc, scheduled_tipoff_utc=game["scheduled_tipoff_utc"],
            training_cutoff_utc=self.freeze["training_cutoff_utc"],
            input_provenance={
                "snapshot_sha256": snapshot.get("sha256"),
                "snapshot_captured_at_utc": snapshot.get("captured_at_utc"),
                "prediction_record_cutoff_utc": record["prediction_cutoff_utc"],
                "history_usable_until_utc": record.get("history_usable_until_utc"),
                "warehouse_release": ((record.get("warehouse_release") or {}).get("base") or {}).get("release_tag"),
                "eligibility_source": "the pregame record's own conditional predictions",
            },
            abstentions=abstentions, window=snapshot.get("window") or self.window,
            dry_run=self.dry_run)


# -------------------------------------------------------------- the record block


@dataclass(frozen=True)
class ThresholdRow:
    """One issued probability, bound to its exact threshold.

    There is no `validated` field, here or anywhere downstream. A flag cannot
    carry evidence; `release_blockers` carries the reasons instead.
    """
    athlete_id: str
    game_id: str
    stat: str
    threshold: float
    probability_over: float
    model_id: str
    model_version: str
    model_sha256: str
    calibration_method: str
    calibrator_id: str
    public_serving_eligible: bool
    expected_value: Optional[float] = None
    expected_value_source: Optional[str] = None
    provider: str = "courtgeek_research"

    @property
    def threshold_key(self) -> str:
        return threshold_key(self.threshold)

    @property
    def identity(self) -> Tuple[str, str, str, str]:
        return (self.athlete_id, self.game_id, self.stat, self.threshold_key)

    @property
    def probability_under(self) -> float:
        return 1.0 - self.probability_over

    def to_json(self) -> Dict[str, Any]:
        return {
            "athlete_id": self.athlete_id, "game_id": self.game_id, "stat": self.stat,
            "threshold": self.threshold, "threshold_key": self.threshold_key,
            "probability_over": self.probability_over, "probability_under": self.probability_under,
            "conditional_on_participation": True,
            "model_id": self.model_id, "model_version": self.model_version,
            "model_sha256": self.model_sha256,
            "calibration_method": self.calibration_method, "calibrator_id": self.calibrator_id,
            "provider": self.provider,
            "expected_value": self.expected_value,
            "expected_value_source": self.expected_value_source,
            "public_serving_eligible": self.public_serving_eligible,
            "release_blockers": sorted(release_blockers(self)),
        }


def release_blockers(row: ThresholdRow) -> List[str]:
    out = ["research_only_label", "no_prospective_pass_recorded"]
    if not row.public_serving_eligible:
        out.append("threshold_quarantined_from_public_serving")
    return out


def assert_bounded(row: ThresholdRow) -> None:
    p = row.probability_over
    if not (0.0 < p < 1.0) or not math.isfinite(p):
        raise ValueError(f"{row.identity}: probability {p} is not strictly inside (0, 1)")
    if row.expected_value is not None and not math.isfinite(float(row.expected_value)):
        raise ValueError(f"{row.identity}: expected value is not finite")


def select_unique(rows: Sequence[ThresholdRow]) -> Dict[Tuple[str, str, str, str], ThresholdRow]:
    """One row per (athlete, game, statistic, exact threshold). A second claim is an error, not a winner."""
    out: Dict[Tuple[str, str, str, str], ThresholdRow] = {}
    for row in rows:
        if row.identity in out:
            raise AmbiguousPrediction(f"two rows for {row.identity}")
        out[row.identity] = row
    return out


def build_block(*, rows: Sequence[ThresholdRow], freeze: Mapping[str, Any], freeze_digest: str,
                issued_at_utc: str, scheduled_tipoff_utc: str, training_cutoff_utc: str,
                input_provenance: Mapping[str, Any],
                abstentions: Sequence[Mapping[str, Any]] = (),
                window: str = PRIMARY_WINDOW, dry_run: bool = False) -> Dict[str, Any]:
    """The versioned `threshold_probabilities` block of a pregame record.

    Immutability is the record's: the block is hashed into the record's own
    `record_sha256`, written O_EXCL at 0444 by `pregame_inference.write_record`,
    and carries its own digest so a later reader can show it was not edited.
    """
    selected = select_unique(rows)
    for row in selected.values():
        assert_bounded(row)
        require_eligible(freeze, row.stat, row.threshold)
    block: Dict[str, Any] = {
        "schema_version": BLOCK_SCHEMA,
        "label": LABEL,
        # A dry run proves the machinery works. It is not evidence and never enters a
        # scored population: `assert_not_dry_run` refuses it, so no fabricated row can
        # be mistaken for a forecast that was issued.
        "dry_run": bool(dry_run),
        "module_version": VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "protocol_freeze_sha256": freeze_digest,
        "arm": PRIMARY_ARM,
        "calibration_method": CALIBRATION_METHOD,
        "model_artifacts_sha256": dict(freeze.get("model_artifacts_sha256") or {}),
        "threshold_grids": {s: list(v) for s, v in sorted((freeze.get("threshold_grids") or {}).items())},
        "public_serving_quarantine": {s: list(public_quarantine(s)) for s in TARGETS},
        "training_cutoff_utc": training_cutoff_utc,
        "issued_at_utc": issued_at_utc,
        "scheduled_tipoff_utc": scheduled_tipoff_utc,
        "window": window,
        "input_provenance": dict(input_provenance),
        "semantics": semantics(),
        "result_kind": RESULT_KIND,
        "published": False,
        "action_pill_enabled": False,
        "rows": [selected[k].to_json() for k in sorted(selected)],
        # One entry per (athlete, statistic) that produced no probability, with its reason.
        # An abstention is never written as a probability of 0.5.
        "abstentions": sorted(({"athlete_id": str(a["athlete_id"]), "stat": str(a["stat"]),
                                "reasons": sorted(set(a.get("reasons") or ["ineligible"]))}
                               for a in abstentions),
                              key=lambda a: (a["athlete_id"], a["stat"])),
        "counts": {
            "rows": len(selected),
            "statistics": sorted({r.stat for r in selected.values()}),
            "per_statistic": {s: sum(1 for r in selected.values() if r.stat == s) for s in TARGETS},
            "public_serving_eligible": sum(1 for r in selected.values() if r.public_serving_eligible),
            "abstentions": len(abstentions),
            "athletes": len({r.athlete_id for r in selected.values()}),
        },
    }
    assert_block_timing(block)
    block["block_sha256"] = sha256(block)
    return block


RECORD_SCHEMA = "pregame-prediction-6"


def attach_to_record(record: Mapping[str, Any], block: Mapping[str, Any]) -> Dict[str, Any]:
    """A v5 pregame record plus a verified threshold block, as a v6 record. Nothing is mutated.

    The block is attached before the record is written, so the record's single
    O_EXCL 0444 write and its own `record_sha256` cover the probabilities. There
    is no second write and no edit path: that is what makes an issued
    probability evidence rather than a claim.
    """
    if record.get("schema_version") != "pregame-prediction-5":
        raise Retrospective(f"threshold probabilities need a released v5 record, not "
                            f"{record.get('schema_version')!r}")
    if not verify_block(block):
        raise Retrospective("threshold block does not verify against its own digest")
    tipoff = record["game"]["scheduled_tipoff_utc"]
    if block["scheduled_tipoff_utc"] != tipoff:
        raise Retrospective("block tip-off differs from the record's")
    if block.get("window") != (record.get("snapshot") or {}).get("window"):
        raise Retrospective("block window differs from the record's snapshot window")
    created = record.get("record_created_at_utc")
    if created and not parse(block["issued_at_utc"]) <= parse(created):
        raise Retrospective("block issued after the record was created")
    out = {k: v for k, v in record.items() if k != "record_sha256"}
    out["schema_version"] = RECORD_SCHEMA
    out["threshold_probabilities"] = dict(block)
    out["record_sha256"] = sha256(out)
    return out


def assert_block_timing(block: Mapping[str, Any]) -> None:
    """training cutoff < issuance < scheduled tip-off, all with explicit zones."""
    cutoff = parse(block["training_cutoff_utc"])
    issued = parse(block["issued_at_utc"])
    tipoff = parse(block["scheduled_tipoff_utc"])
    if not cutoff < issued:
        raise Retrospective(f"training cutoff {cutoff} is not before issuance {issued}")
    if not issued < tipoff:
        raise Retrospective(f"issuance {issued} is not before tip-off {tipoff}")


def verify_block(block: Mapping[str, Any]) -> bool:
    if block.get("schema_version") != BLOCK_SCHEMA:
        return False
    body = {k: v for k, v in block.items() if k != "block_sha256"}
    return block.get("block_sha256") == sha256(body)


def assert_block_unmodified(block: Mapping[str, Any], expected_digest: str) -> None:
    """An issued probability is evidence only if it is the one that was issued."""
    if not verify_block(block):
        raise Retrospective("threshold block does not verify against its own digest")
    if block["block_sha256"] != expected_digest:
        raise Retrospective(f"threshold block digest {block['block_sha256']} is not the recorded {expected_digest}")


def assert_issued_before_tipoff(block: Mapping[str, Any], actual_tipoff_utc: str) -> None:
    """The scheduled tip-off was the pregame bound; the actual tip-off is the one that counts afterwards."""
    assert_block_timing(block)
    if not parse(block["issued_at_utc"]) < parse(actual_tipoff_utc):
        raise Retrospective(f"issued at {block['issued_at_utc']}, not before the actual tip-off {actual_tipoff_utc}")


def assert_not_dry_run(block: Mapping[str, Any]) -> None:
    if block.get("dry_run"):
        raise Retrospective("a dry-run block is not evidence and may not be scored")


def assert_model_identity(block: Mapping[str, Any], freeze: Mapping[str, Any]) -> None:
    """A silent model or grid change is a protocol break, not a new data point."""
    if block.get("arm") != freeze["selection"]["arm"] or \
            block.get("calibration_method") != freeze["selection"]["calibration_method"]:
        raise FreezeViolation("block arm or calibration method differs from the freeze")
    if (block.get("model_artifacts_sha256") or {}) != (freeze.get("model_artifacts_sha256") or {}):
        raise FreezeViolation("block model hashes differ from the freeze")
    frozen_grids = {s: [float(t) for t in v] for s, v in (freeze.get("threshold_grids") or {}).items()}
    block_grids = {s: [float(t) for t in v] for s, v in (block.get("threshold_grids") or {}).items()}
    if block_grids != frozen_grids:
        raise FreezeViolation("block threshold grids differ from the freeze")


# ------------------------------------------------------------------- outcomes


def threshold_outcome(participation_label: str, observed: Optional[float], threshold: float) -> str:
    """Label one issued threshold row from the already-settled participation outcome.

    `participation_label` is `prospective_protocol.label`'s verdict, computed from the
    same box-score evidence and the same 24-hour settle delay. Nothing new is fetched
    and nothing is re-derived: a DNP leaves the population, it does not become an UNDER.
    """
    if participation_label == "excluded_postponed":
        return "excluded_postponed"
    if participation_label == "pending":
        return "pending"
    if participation_label == "dnp":
        return "excluded_dnp"
    if participation_label != "played":
        return "unknown"
    if observed is None or not math.isfinite(float(observed)):
        return "unknown"
    if float(observed) == float(threshold):
        return "excluded_push"
    return td.OVER if float(observed) > float(threshold) else td.UNDER


# ------------------------------------------------------------------ observations


@dataclass(frozen=True)
class Observation:
    """One scored prospective row: a probability issued before a game, met by an outcome."""
    game_id: str
    athlete_id: str
    window: str
    stat: str
    threshold: float
    probability_over: float
    outcome: str
    issued_at_utc: str
    actual_tipoff_utc: str
    record_sha256: str
    block_sha256: str
    outcome_sha256: str
    subgroups: Tuple[str, ...] = ()

    @property
    def key(self) -> Tuple[str, str, str, str, str]:
        return (self.game_id, self.athlete_id, self.window, self.stat, threshold_key(self.threshold))

    @property
    def player_game(self) -> str:
        return f"{self.athlete_id}:{self.game_id}"

    @property
    def y(self) -> float:
        return 1.0 if self.outcome == td.OVER else 0.0


def observations_from(record: Mapping[str, Any], outcome: Mapping[str, Any],
                      freeze: Mapping[str, Any]) -> Tuple[List[Observation], List[Dict[str, Any]]]:
    """Scored rows from one immutable record and its settled outcome file.

    Nothing is fetched and nothing is re-derived. The outcome file already carries
    the participation label and the published PTS/REB/AST values, so a threshold
    label is a pure function of what settlement has already written: the
    settlement process is extended by a derivation, not by a new collection step.
    """
    block = record.get("threshold_probabilities") or {}
    if not block:
        return [], [{"reason": "record_carries_no_threshold_block"}]
    assert_not_dry_run(block)
    assert_block_unmodified(block, block.get("block_sha256", ""))
    assert_model_identity(block, freeze)
    if record.get("schema_version") != RECORD_SCHEMA:
        raise Retrospective(f"threshold rows in a {record.get('schema_version')!r} record")
    prov = record.get("provenance") or {}
    if prov.get("mode") != "pregame" or prov.get("authentic_pregame") is not True:
        return [], [{"reason": "not_authentic_pregame"}]
    tip = (outcome.get("sources") or {}).get("actual_tipoff") or {}
    if tip.get("status") == "contradictory":
        return [], [{"reason": f"actual_tipoff_contradictory:{tip.get('reason')}"}]
    actual = pr.actual_tipoff(record["game"]["scheduled_tipoff_utc"],
                              tip.get("first_play_wallclock_utc") if tip.get("status") == "verified" else None)
    actual_iso = actual.isoformat().replace("+00:00", "Z")
    assert_issued_before_tipoff(block, actual_iso)
    players = {str(p["athlete_id"]): p for p in record.get("players") or []}
    settled = outcome.get("players") or {}
    grids = freeze.get("threshold_grids") or {}
    medians = {s: float(np.median([float(t) for t in grids[s]])) for s in grids}
    out: List[Observation] = []
    skipped: List[Dict[str, Any]] = []
    for row in block.get("rows") or []:
        aid, stat = str(row["athlete_id"]), str(row["stat"])
        player = players.get(aid)
        settle = settled.get(aid)
        if player is None or settle is None:
            skipped.append({"athlete_id": aid, "stat": stat, "reason": "no_record_or_outcome_row"})
            continue
        label = threshold_outcome(str(settle.get("label")), settle.get(stat), float(row["threshold"]))
        if label not in SCORED_OUTCOMES:
            skipped.append({"athlete_id": aid, "stat": stat, "threshold": row["threshold"], "reason": label})
            continue
        out.append(Observation(
            game_id=str(record["game"]["game_id"]), athlete_id=aid, window=str(block["window"]),
            stat=stat, threshold=float(row["threshold"]),
            probability_over=float(row["probability_over"]), outcome=label,
            issued_at_utc=str(block["issued_at_utc"]), actual_tipoff_utc=actual_iso,
            record_sha256=str(record["record_sha256"]), block_sha256=str(block["block_sha256"]),
            outcome_sha256=str(outcome["outcome_sha256"]),
            subgroups=subgroups_of(player, record["game"], float(row["threshold"]),
                                   medians.get(stat, 0.0))))
    return out, skipped


def assert_unique_observations(observations: Sequence[Observation]) -> None:
    """One scored row per (game, athlete, window, statistic, threshold)."""
    seen: Dict[Tuple[str, str, str, str, str], Observation] = {}
    for obs in observations:
        if obs.key in seen:
            raise AmbiguousPrediction(f"duplicate evaluation record for {obs.key}")
        seen[obs.key] = obs


def assert_windows_not_pooled(observations: Sequence[Observation]) -> None:
    """T-90 and T-30 are the same prediction twice; pooling them doubles the apparent sample."""
    windows = {obs.window for obs in observations}
    if len(windows) > 1:
        raise Retrospective(f"two capture windows in one scored population: {sorted(windows)}; "
                            "score each window separately")


def assert_issued(observations: Sequence[Observation]) -> None:
    for obs in observations:
        if not parse(obs.issued_at_utc) < parse(obs.actual_tipoff_utc):
            raise Retrospective(f"{obs.key}: issued at or after tip-off")


def population_digest(observations: Sequence[Observation]) -> str:
    """Identifies the exact scored population, so a second analysis of it can be refused."""
    return sha256(sorted([list(o.key) + [o.record_sha256, o.outcome_sha256] for o in observations]))


def analysis_entry(digest: str, observations: Sequence[Observation], *,
                   analysed_at_utc: str, out: str = "") -> Dict[str, Any]:
    """The ledger row an analysis leaves behind, so the next one can be refused.

    It records the population by game id as well as by digest, because a digest
    only catches an identical re-run. Growing the window by one game changes the
    digest and leaves the earlier games in place, which is the exact manoeuvre
    the stopping rule exists to stop.
    """
    return {"schema_version": ANALYSIS_LEDGER_SCHEMA, "protocol_version": PROTOCOL_VERSION,
            "population_digest": digest,
            "statistics": sorted({o.stat for o in observations}),
            "windows": sorted({o.window for o in observations}),
            "game_ids": sorted({o.game_id for o in observations}),
            "player_games": len({(o.game_id, o.athlete_id) for o in observations}),
            "rows": len(observations), "analysed_at_utc": analysed_at_utc, "out": out}


def assert_first_analysis(previous: Sequence[Mapping[str, Any]], digest: str,
                          observations: Sequence[Observation]) -> None:
    """The stopping rule, enforced rather than described.

    Repeatedly analysing a growing population and stopping at a good result is
    the failure the brief names. Any earlier analysis of this statistic in this
    protocol closes it: a second look needs a new protocol version and a new window.

    Three separate refusals, because one is not enough. The digest catches an
    identical re-run. The statistic check closes a market after one look. The
    game-overlap check catches the case the other two would let through: a
    *different* population, of the same market, that still contains games already
    analysed once -- which is what adding a week to the window and looking again
    actually is.
    """
    stats = {o.stat for o in observations}
    games = {o.game_id for o in observations}
    for row in previous:
        if row.get("population_digest") == digest:
            raise Retrospective("this exact population has already been analysed")
        shared_stats = set(row.get("statistics") or ()) & stats
        if shared_stats:
            raise Retrospective(f"{sorted(shared_stats)} already analysed once under this protocol")
        shared_games = set(row.get("game_ids") or ()) & games
        if shared_games:
            raise Retrospective(
                f"{len(shared_games)} of these {len(games)} games were already analysed "
                f"(e.g. {sorted(shared_games)[:3]}); an overlapping population is a second look")


# ---------------------------------------------------------- predeclared criteria


@dataclass(frozen=True)
class Criteria:
    """Acceptance criteria, declared before any prospective outcome exists.

    The aggregate gates are WP-F.3's. The per-threshold and per-subgroup ECE
    gates are new, and the reason is in `known_weaknesses`: PTS passed WP-F.3 on
    an aggregate ECE of 0.0221 with its 7.5 line at 0.0526. An aggregate average
    over 28 thresholds hides exactly the band a reader cares about, so it is no
    longer sufficient on its own.
    """
    must_beat: Tuple[str, ...] = ("normal_l10", "train_rate")
    max_ece: float = pr.ECE_MAX
    max_threshold_ece: float = pr.ECE_MAX
    max_subgroup_ece: float = pr.ECE_MAX
    max_monotonicity_violations: int = 0
    #: Measured against WP-F.3's holdout log loss for the same statistic. A prospective
    #: window that is much worse is a drift signal, not a pass.
    max_log_loss_degradation: float = 0.10
    #: Sample support. Distinct GAMES is the binding count: one game contributes many
    #: correlated player-games and far more correlated threshold rows.
    min_games: int = 150
    min_player_games: int = 2500
    min_observation_days: int = pr.MIN_OBSERVATION_DAYS
    max_observation_days: int = 120
    min_capture_rate: float = pr.CAPTURE_RATE_MIN
    #: Reliability tiers and their support, as in WP-F.3.
    min_tier_rows: int = 500
    min_tier_games: int = 100
    min_threshold_rows: int = 500
    min_subgroup_rows: int = pr.RELIABLE_N
    bootstrap_reps: int = pr.BOOTSTRAP_REPS
    bootstrap_seed: int = 8037

    def document(self) -> Dict[str, Any]:
        return {
            "declared_before_any_prospective_outcome": True,
            "thresholds": {
                "must_beat": list(self.must_beat), "max_ece": self.max_ece,
                "max_threshold_ece": self.max_threshold_ece, "max_subgroup_ece": self.max_subgroup_ece,
                "max_monotonicity_violations": self.max_monotonicity_violations,
                "max_log_loss_degradation": self.max_log_loss_degradation,
                "min_games": self.min_games, "min_player_games": self.min_player_games,
                "min_observation_days": self.min_observation_days,
                "max_observation_days": self.max_observation_days,
                "min_capture_rate": self.min_capture_rate,
                "min_tier_rows": self.min_tier_rows, "min_tier_games": self.min_tier_games,
                "min_threshold_rows": self.min_threshold_rows,
                "min_subgroup_rows": self.min_subgroup_rows,
                "bootstrap_reps": self.bootstrap_reps, "bootstrap_seed": self.bootstrap_seed,
            },
            "FAIL": [
                "any monotonicity violation across increasing thresholds",
                f"aggregate expected calibration error above {self.max_ece}",
                f"any supported threshold with at least {self.min_threshold_rows} rows above "
                f"ECE {self.max_threshold_ece}",
                f"any qualified subgroup above ECE {self.max_subgroup_ece}",
                "failure to beat normal_l10 on log loss with a game-clustered CI excluding zero",
                "failure to beat train_rate on log loss with a game-clustered CI excluding zero",
                f"prospective log loss worse than the WP-F.3 holdout by more than "
                f"{self.max_log_loss_degradation:.0%}",
                "any row that cannot be shown to have been issued before its tip-off",
                "a model, grid, correction spec or calibration change inside the window",
            ],
            "PASS": [
                "every FAIL condition absent",
                f"at least {self.min_games} distinct games and {self.min_player_games} player-games "
                f"in the primary window",
                f"capture rate at or above {self.min_capture_rate}",
                f"at least one probability tier qualified at >= {self.min_tier_rows} rows and "
                f">= {self.min_tier_games} distinct games",
                "no qualified subgroup worse than the reference on log loss",
            ],
            "INCONCLUSIVE": ["neither PASS nor FAIL is fully met; the usual case is insufficient support"],
            "per_statistic": "PTS, REB and AST are judged separately; a pass on one never authorises another",
            "what_a_pass_authorises": (
                "a reviewed decision about whether a probability could ever be shown, taken by the "
                "owner. Not publication by itself, not an Action Pill, and never a quarantined "
                "threshold."),
            "justification_for_additional_criteria": {
                "max_threshold_ece": ("WP-F.3's aggregate-only gate passed PTS at 0.0221 while eleven of "
                                      "its thresholds exceeded 0.03 and 7.5 reached 0.0526. A mean over "
                                      "a 28-point grid is not a statement about any line in it."),
                "max_subgroup_ece": ("four qualified PTS subgroups, two REB and two AST subgroups exceeded "
                                     "0.03 on the same holdout, all concentrated in recent-DNP "
                                     "populations. A model trained only on played games is least "
                                     "trustworthy exactly there."),
                "min_games": ("threshold rows are nested inside player-games inside games. 3,975 PTS "
                              "player-games in WP-F.3 were only 214 games, and the game-clustered "
                              "intervals were several times the row-level ones. Distinct games is the "
                              "honest unit."),
                "max_log_loss_degradation": ("the WP-F.3 holdout crossed a season boundary and its "
                                             "next-season segment was worse than validation. A "
                                             "prospective window is another new population, so drift "
                                             "is measured rather than assumed away."),
                "single_analysis": ("one analysis, after the counts are met, with no metric inspected "
                                    "before then. Looking repeatedly and stopping at a pass is the "
                                    "same error as fitting to the test split, more slowly."),
            },
        }


def sample_met(days_observed: int, games: int, player_games: int, criteria: Criteria) -> bool:
    return (days_observed >= criteria.min_observation_days and games >= criteria.min_games
            and player_games >= criteria.min_player_games)


def analysis_due(days_observed: int, games: int, player_games: int, criteria: Criteria) -> bool:
    """The only moment a metric may be looked at: counts only until then."""
    return sample_met(days_observed, games, player_games, criteria) or \
        days_observed >= criteria.max_observation_days


# ------------------------------------------------------------------- the protocol


def build_protocol(frozen_inputs: Mapping[str, Any], criteria: Criteria = Criteria()) -> Dict[str, Any]:
    """The prospective threshold-probability protocol. A new document; nothing existing is edited."""
    return {
        "version": PROTOCOL_VERSION,
        "label": LABEL,
        "module_version": VERSION,
        "status": "frozen before any prospective threshold probability is issued",
        "relationship_to_existing_protocols": {
            "prospective-protocol-1": ("untouched and still in force for the 8C-vs-8B pipeline comparison. "
                                       "Its own rules say a changed endpoint ends it, so thresholds are "
                                       "not added to it; this is a separate protocol with its own window."),
            "step8d-protocol-2": "untouched; the 8D.1 INCONCLUSIVE verdict stands",
            "WP-F.3": ("its PASS verdicts are preserved as historical fact. They authorised this "
                       "protocol and nothing else."),
        },
        "scope": ("Prospective, pregame-issued threshold probabilities for PTS, REB and AST from the "
                  "frozen no_minutes_all_train LightGBM models with identity calibration, scored against "
                  "settled box-score outcomes. Private research records only; nothing is published."),
        "frozen_inputs": dict(frozen_inputs),
        "windows": {
            "names": list(WINDOWS), "primary": PRIMARY_WINDOW,
            "tolerance_minutes": pr.WINDOW_TOLERANCE.total_seconds() / 60,
            "secondary_note": ("T-30 is scored separately with the same rules and reported. It is the same "
                               "prediction a second time, so the two windows are never pooled into one "
                               "population: `assert_windows_not_pooled` refuses it."),
            "missed_window": "counted as missed, never back-filled or replayed into the population",
        },
        "issuance": {
            "block": BLOCK_SCHEMA,
            "rule": "training cutoff < issuance < scheduled tip-off, every timestamp zoned",
            "immutability": ("written O_EXCL at 0444 inside the existing pregame record, hashed into the "
                             "record's own digest and carrying its own block digest"),
            "ambiguity": "one row per (athlete, game, statistic, exact threshold); a second claim is refused",
            "rejections": ["thresholds outside the frozen grid",
                           "whole-number thresholds, until push handling exists",
                           "thresholds the independent evaluation did not support"],
            "abstention": "recorded with its reason; an abstained row is never a probability of 0.5",
        },
        "semantics": semantics(),
        "population": {
            "game_eligible": ["NBA regular season, play-in or playoff game",
                              "scheduled tip-off later than this protocol's freeze time",
                              "final status confirmed after the 24 h settle delay"],
            "row_eligible": ["the pregame record verifies and its provenance is authentic pregame",
                             "the threshold block verifies against its recorded digest",
                             "every timing check passes",
                             "the block's model hashes and grids equal this protocol's",
                             f"the outcome is {' or '.join(SCORED_OUTCOMES)}"],
            "excluded_outcomes": {"excluded_dnp": "the player did not play; never scored as an UNDER",
                                  "excluded_push": "cannot arise on a half-point grid; refused if it does",
                                  "unknown": "no authoritative evidence; counted and excluded",
                                  "pending": "not settled yet",
                                  "excluded_postponed": "game postponed, suspended or cancelled"},
        },
        "outcomes": {
            "source": "the existing settlement process: verified completed player statistics, "
                      "finalized no earlier than game end + 24 h from a fresh read-only retrieval",
            "settle_delay_hours": pr.SETTLE_DELAY.total_seconds() / 3600,
            "labels": list(OUTCOMES),
            "derivation": ("the participation label is the existing one; the threshold label is a "
                           "deterministic function of it and the settled stat value. No new source."),
            "corrections": "a later retrieval writes a new outcome file; differences are reported, nothing is edited",
        },
        "metrics": {
            "primary": "log loss",
            "secondary": ["Brier score", "expected calibration error (10 equal-width bins)",
                          "reliability table with bin counts", "per-threshold calibration",
                          "qualified-subgroup calibration", "monotonicity audit",
                          "probability-tier reliability for OVER and UNDER"],
            "baselines": list(criteria.must_beat),
            "uncertainty": {"method": "bootstrap resampling whole games",
                            "reps": criteria.bootstrap_reps, "seed": criteria.bootstrap_seed,
                            "interval": "95% percentile",
                            "why": "threshold rows nest inside player-games inside games; row-level "
                                   "intervals would overstate the evidence several-fold"},
        },
        "tiers": {"edges": [list(t) for t in te.TIERS],
                  "sides": ["over", "under"],
                  "support": {"min_rows": criteria.min_tier_rows, "min_distinct_games": criteria.min_tier_games},
                  "rule": ("a tier below its support minimum is reported as counts, never as a rate to "
                           "rely on; an estimated 85% is never stated as an established 85% success rate")},
        "subgroups": {
            "source": "the record's own sealed pregame subgroup labels (pregame-subgroup-labels-1), plus "
                      "home/away and threshold band",
            "groups": ["home/away", "back-to-back", "low vs rotation minutes (L10 < 15)",
                       "DNP in last 10 (0, 1-3, 4+)", "team changed in last 10", "threshold band"],
            "unavailable": {"starter_bench": ("ESPN's starter flag is a post-game box-score field and no "
                                              "pregame lineup source is stored; playing-time bands stand "
                                              "in and are not the same thing")},
            "min_rows": criteria.min_subgroup_rows,
        },
        "sample_and_stopping": {
            "observation_unit": "a scored threshold row in the primary window",
            "binding_count": "distinct games",
            "min_games": criteria.min_games, "min_player_games": criteria.min_player_games,
            "min_observation_days": criteria.min_observation_days,
            "max_observation_days": criteria.max_observation_days,
            "stopping_rule": ("one analysis per statistic, on the first day both the day count and the "
                              "sample counts are met. No metric is computed or inspected before then. If "
                              "the counts are not met by max_observation_days the analysis runs once and "
                              "the verdict can be at best INCONCLUSIVE."),
            "enforcement": "assert_first_analysis refuses a second analysis of a statistic or population",
        },
        "acceptance_criteria": criteria.document(),
        "integrity": {
            "prevented": ["retrospective issuance", "duplicate evaluation records",
                          "modified issued probabilities", "post-game feature leakage",
                          "pooling T-90 and T-30 as independent observations",
                          "silent model, grid or threshold changes"],
            "mechanisms": {
                "retrospective_issuance": "assert_issued_before_tipoff against the actual tip-off",
                "duplicate_records": "assert_unique_observations on the full row identity",
                "modified_probabilities": "assert_block_unmodified against the recorded block digest",
                "postgame_leakage": "the existing feature cutoff and timing rule, re-checked per record",
                "window_pooling": "assert_windows_not_pooled",
                "silent_changes": "assert_model_identity against the frozen hashes and grids",
            },
        },
        "fail_closed": {
            "unsupported_threshold": "refused, not extrapolated",
            "stale_history": "abstain; never predicted from stale features",
            "source_failure": "no record is written; logged",
            "hash_mismatch": "the run aborts before inference",
            "quarantined_threshold": "issued and scored privately; never publicly eligible",
        },
        "line_coverage": {
            "rule": ("coverage of actual available lines is reported separately from research-grid "
                     "performance. A research threshold is not a sportsbook line and no row may be "
                     "presented as one."),
            "no_sportsbook_inputs": "no odds, line or spread data is an input anywhere in this pipeline",
        },
        "rules": ["every metric is reported, including failures",
                  "no public predictions; records stay in private research storage",
                  "no Action Pill is enabled by any result here",
                  "a bug found after the analysis is reported with both results; nothing is re-selected"],
    }


def protocol_sha256(protocol: Mapping[str, Any]) -> str:
    return sha256(protocol)


_REQUIRED_FROZEN = ("protocol_freeze_sha256", "model_artifacts_sha256", "threshold_grids",
                    "calibration_provenance", "training_cutoff_utc", "correction_specs",
                    "independent_evaluation_freeze_sha256")


def validate_protocol(p: Mapping[str, Any]) -> List[str]:
    """Structural errors; an empty list means the document is valid."""
    errors: List[str] = []
    if p.get("version") != PROTOCOL_VERSION:
        errors.append("version")
    if p.get("label") != LABEL:
        errors.append("label")
    fi = p.get("frozen_inputs") or {}
    for k in _REQUIRED_FROZEN:
        if not fi.get(k):
            errors.append(f"frozen_inputs.{k}")
    for name, digest in sorted((fi.get("model_artifacts_sha256") or {}).items()):
        if not (isinstance(digest, str) and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)):
            errors.append(f"frozen_inputs.model_artifacts_sha256.{name}")
    for stat in TARGETS:
        grid = (fi.get("threshold_grids") or {}).get(stat)
        if not grid or not all(td.is_half_point(float(t)) for t in grid):
            errors.append(f"frozen_inputs.threshold_grids.{stat}")
    w = p.get("windows") or {}
    if tuple(w.get("names") or ()) != tuple(WINDOWS) or w.get("primary") != PRIMARY_WINDOW:
        errors.append("windows")
    ac = p.get("acceptance_criteria") or {}
    if not ac.get("declared_before_any_prospective_outcome"):
        errors.append("acceptance_criteria.declared_before_any_prospective_outcome")
    th = ac.get("thresholds") or {}
    for k in ("max_ece", "max_threshold_ece", "max_subgroup_ece", "min_games", "min_player_games"):
        if not th.get(k):
            errors.append(f"acceptance_criteria.thresholds.{k}")
    for k in ("FAIL", "PASS", "INCONCLUSIVE"):
        if not ac.get(k):
            errors.append(f"acceptance_criteria.{k}")
    if (p.get("outcomes") or {}).get("settle_delay_hours") != 24:
        errors.append("outcomes.settle_delay_hours")
    if not (p.get("integrity") or {}).get("prevented"):
        errors.append("integrity.prevented")
    return errors


# --------------------------------------------------------------------- scoring


def subgroups_of(record_player: Mapping[str, Any], game: Mapping[str, Any],
                 threshold: float, grid_median: float) -> Tuple[str, ...]:
    """Slices built from the record's own sealed pregame labels. Nothing is recomputed from features."""
    out: List[str] = []
    team = str(record_player.get("team_id") or "")
    home = str(game.get("home_team_id") or "")
    out.append("home" if team and team == home else "away" if team else "home_away_indeterminate")
    labels = ((record_player.get("subgroup_labels") or {}).get("labels") or {})
    for name in ("back_to_back", "low_minutes_l10", "dnp_l10", "team_changed_l10"):
        value = labels.get(name)
        out.append(f"{name}:{value}" if value else f"{name}:missing")
    out.append("threshold_high" if float(threshold) >= grid_median else "threshold_low")
    return tuple(out)


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10) -> List[Dict[str, Any]]:
    idx = np.minimum((np.asarray(p) * bins).astype(int), bins - 1)
    out: List[Dict[str, Any]] = []
    for b in range(bins):
        mask = idx == b
        n = int(mask.sum())
        row: Dict[str, Any] = {"bin": [b / bins, (b + 1) / bins], "rows": n}
        if n:
            row.update(mean_predicted=float(np.asarray(p)[mask].mean()),
                       observed_frequency=float(np.asarray(y)[mask].mean()))
            row["gap"] = row["observed_frequency"] - row["mean_predicted"]
        out.append(row)
    return out


def metrics(y: np.ndarray, p: np.ndarray, bins: int = 10) -> Dict[str, Any]:
    p = np.clip(np.asarray(p, dtype=float), tp.EPS, 1 - tp.EPS)
    y = np.asarray(y, dtype=float)
    return {"rows": int(len(y)), "base_rate": float(y.mean()) if len(y) else None,
            "mean_predicted": float(p.mean()) if len(y) else None,
            "log_loss": tp.log_loss(y, p), "brier": tp.brier(y, p),
            "ece": pb.calibration(y, p, bins)["ece"],
            "reliability": reliability(y, p, bins)}


def per_threshold(observations: Sequence[Observation], criteria: Criteria,
                  bins: int = 10) -> Dict[str, Any]:
    """Calibration at each exact threshold. The gate WP-F.3 lacked is applied here."""
    by: Dict[str, List[Observation]] = defaultdict(list)
    for obs in observations:
        by[threshold_key(obs.threshold)].append(obs)
    out: Dict[str, Any] = {}
    for key, rows in sorted(by.items()):
        y = np.array([o.y for o in rows])
        p = np.array([o.probability_over for o in rows])
        qualified = len(rows) >= criteria.min_threshold_rows
        m = metrics(y, p, bins)
        out[key] = {"threshold": float(key), "rows": len(rows),
                    "distinct_games": len({o.game_id for o in rows}),
                    "qualified": qualified,
                    "min_rows_required": criteria.min_threshold_rows,
                    "base_rate": m["base_rate"], "mean_predicted": m["mean_predicted"],
                    "log_loss": m["log_loss"], "brier": m["brier"], "ece": m["ece"],
                    "above_ece_limit": bool(qualified and m["ece"] > criteria.max_threshold_ece),
                    "public_serving_eligible": float(key) not in set(public_quarantine(rows[0].stat))}
        if not qualified:
            out[key]["note"] = "below the predeclared minimum; counts only, and no gate is applied"
    return out


def subgroup_scores(observations: Sequence[Observation], reference: Mapping[Tuple, float],
                    criteria: Criteria, bins: int = 10) -> Dict[str, Any]:
    membership: Dict[str, List[int]] = defaultdict(list)
    for idx, obs in enumerate(observations):
        for name in obs.subgroups:
            membership[name].append(idx)
    y = np.array([o.y for o in observations])
    p = np.array([o.probability_over for o in observations])
    ref = np.array([reference.get(o.key, float("nan")) for o in observations])
    out: Dict[str, Any] = {}
    for name, indices in sorted(membership.items()):
        sel = np.array(indices)
        qualified = len(sel) >= criteria.min_subgroup_rows
        m = metrics(y[sel], p[sel], bins)
        row = {"rows": int(len(sel)),
               "distinct_games": len({observations[i].game_id for i in indices}),
               "distinct_player_games": len({observations[i].player_game for i in indices}),
               "qualified": qualified, "base_rate": m["base_rate"],
               "log_loss": m["log_loss"], "ece": m["ece"],
               "above_ece_limit": bool(qualified and m["ece"] > criteria.max_subgroup_ece)}
        if np.isfinite(ref[sel]).all():
            row["reference_log_loss"] = tp.log_loss(y[sel], np.clip(ref[sel], tp.EPS, 1 - tp.EPS))
            row["log_loss_minus_reference"] = row["log_loss"] - row["reference_log_loss"]
            row["beats_reference"] = row["log_loss"] < row["reference_log_loss"]
        if not qualified:
            row["note"] = "below the predeclared subgroup minimum; counts only, and no gate is applied"
        out[name] = row
    return out


def compare(observations: Sequence[Observation], reference: Mapping[Tuple, float],
            criteria: Criteria) -> Dict[str, Any]:
    """Game-clustered paired bootstrap of the log-loss difference against one reference."""
    y = np.array([o.y for o in observations])
    p = np.clip(np.array([o.probability_over for o in observations]), tp.EPS, 1 - tp.EPS)
    missing = [o.key for o in observations if o.key not in reference]
    if missing:
        return {"available": False, "reason": f"{len(missing)} rows without a reference value"}
    q = np.clip(np.array([reference[o.key] for o in observations]), tp.EPS, 1 - tp.EPS)
    games = [o.game_id for o in observations]
    boot = pr.paired_bootstrap(games, pr.log_loss(y, p), pr.log_loss(y, q),
                               reps=criteria.bootstrap_reps, seed=criteria.bootstrap_seed)
    return {"available": True, "log_loss": tp.log_loss(y, p), "reference_log_loss": tp.log_loss(y, q),
            "delta_log_loss": boot["point"], "ci95": boot["ci95"], "state": boot["state"],
            "beaten": boot["state"] == "better"}


def line_coverage(observations: Sequence[Observation], available_lines: Mapping[str, Sequence[float]],
                  freeze: Mapping[str, Any]) -> Dict[str, Any]:
    """How much of a real line list the research grid would have answered, reported on its own.

    `available_lines` is whatever list of actually-offered thresholds the owner
    supplies. It is never an input to a model and never a label; this is a
    coverage count and nothing else.
    """
    out: Dict[str, Any] = {"note": semantics()["research_thresholds"], "per_statistic": {}}
    issued = defaultdict(set)
    for obs in observations:
        issued[obs.stat].add(float(obs.threshold))
    for stat in TARGETS:
        lines = sorted({float(t) for t in (available_lines.get(stat) or ())})
        answerable, refused = [], []
        for line in lines:
            e = eligibility(freeze, stat, line)
            (answerable if e["research_eligible"] else refused).append(
                {"threshold": line, "reasons": e["reasons"], "public_serving_eligible": e["public_serving_eligible"]})
        out["per_statistic"][stat] = {
            "available_lines": len(lines),
            "answerable": len(answerable),
            "refused": refused,
            "publicly_eligible": sum(1 for a in answerable if a["public_serving_eligible"]),
            "coverage": (len(answerable) / len(lines)) if lines else None,
            "research_grid_thresholds_issued": sorted(issued.get(stat, ())),
        }
    return out


def score(stat: str, observations: Sequence[Observation], *, freeze: Mapping[str, Any],
          references: Mapping[str, Mapping[Tuple, float]], criteria: Criteria = Criteria(),
          days_observed: int, eligible_game_windows: int, captured_game_windows: int,
          monotonicity_violations: int, previous_analyses: Sequence[Mapping[str, Any]] = (),
          bins: int = 10) -> Dict[str, Any]:
    """One analysis of one statistic in one window. Every integrity guard runs before any metric."""
    rows = [o for o in observations if o.stat == stat]
    scored = [o for o in rows if o.outcome in SCORED_OUTCOMES]
    assert_unique_observations(rows)
    assert_windows_not_pooled(rows)
    assert_issued(scored)
    digest = population_digest(scored)
    assert_first_analysis(previous_analyses, digest, scored)
    games = len({o.game_id for o in scored})
    player_games = len({o.player_game for o in scored})
    capture_rate = (captured_game_windows / eligible_game_windows) if eligible_game_windows else None
    excluded = {label: sum(1 for o in rows if o.outcome == label)
                for label in OUTCOMES if label not in SCORED_OUTCOMES}
    grid = [float(t) for t in (freeze.get("threshold_grids") or {}).get(stat, ())]
    grid_median = float(np.median(grid)) if grid else 0.0
    y = np.array([o.y for o in scored])
    p = np.array([o.probability_over for o in scored])
    result: Dict[str, Any] = {
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "label": LABEL,
        "result_kind": RESULT_KIND, "prospective": True, "stat": stat,
        "window": rows[0].window if rows else PRIMARY_WINDOW,
        "population_digest": digest, "statistics": [stat],
        "support": {"rows": len(scored), "distinct_games": games, "distinct_player_games": player_games,
                    "days_observed": days_observed, "grid_median": grid_median,
                    "capture_rate": capture_rate,
                    "eligible_game_windows": eligible_game_windows,
                    "captured_game_windows": captured_game_windows,
                    "sample_met": sample_met(days_observed, games, player_games, criteria),
                    "analysis_due": analysis_due(days_observed, games, player_games, criteria)},
        "excluded_outcomes": excluded,
        "semantics": semantics(),
        "published": False, "action_pill_enabled": False,
    }
    if not len(scored):
        result["metrics"] = None
        result["verdict"] = {"verdict": "INCONCLUSIVE", "fails": [], "shortfalls": ["no scored rows"]}
        return result
    result["metrics"] = metrics(y, p, bins)
    # The same rows read as UNDER events: 1 - p against the complementary outcome.
    result["metrics_under"] = metrics(1.0 - y, 1.0 - p, bins)
    result["per_threshold"] = per_threshold(scored, criteria, bins)
    result["tiers_over"] = te.tier_table(p, y, [o.game_id for o in scored],
                                         [o.player_game for o in scored], _tier_criteria(criteria))
    under_p, under_y = te.under_view(p, y)
    result["tiers_under"] = te.tier_table(under_p, under_y, [o.game_id for o in scored],
                                          [o.player_game for o in scored], _tier_criteria(criteria))
    # The reference inside a subgroup is normal_l10: the same baseline WP-F.3 used, so a
    # subgroup comparison here is comparable to the one measured there.
    result["subgroups"] = subgroup_scores(scored, references.get("normal_l10", {}), criteria, bins)
    result["comparisons"] = {name: compare(scored, references.get(name, {}), criteria)
                             for name in criteria.must_beat}
    result["monotonicity"] = {"violations": int(monotonicity_violations),
                              "limit": criteria.max_monotonicity_violations,
                              "note": "audited at issuance, per player-game, across the full grid"}
    result["independent_reference"] = {
        "log_loss": ((freeze.get("independent_evaluation") or {}).get("log_loss") or {}).get(stat),
        "source": "WP-F.3 independent chronological holdout",
    }
    result["verdict"] = verdict(stat, result=result, criteria=criteria)
    result["result_sha256"] = sha256({k: v for k, v in result.items() if k != "result_sha256"})
    return result


def _tier_criteria(criteria: Criteria) -> te.Criteria:
    """WP-F.3's tier table, driven by this protocol's support minimums."""
    return te.Criteria(min_tier_rows=criteria.min_tier_rows, min_tier_games=criteria.min_tier_games)


def verdict(stat: str, *, result: Mapping[str, Any], criteria: Criteria) -> Dict[str, Any]:
    """PASS, FAIL or INCONCLUSIVE for one statistic. FAIL is decided first and is not overridable."""
    fails: List[str] = []
    shortfalls: List[str] = []
    m = result.get("metrics") or {}
    mono = (result.get("monotonicity") or {}).get("violations", 0)
    if mono > criteria.max_monotonicity_violations:
        fails.append(f"{mono} monotonicity violations")
    if m.get("ece") is not None and m["ece"] > criteria.max_ece:
        fails.append(f"aggregate ECE {m['ece']:.4f} above {criteria.max_ece}")
    for key, row in sorted((result.get("per_threshold") or {}).items()):
        if row.get("above_ece_limit"):
            fails.append(f"threshold {key} ECE {row['ece']:.4f} above {criteria.max_threshold_ece}")
    for name, row in sorted((result.get("subgroups") or {}).items()):
        if row.get("above_ece_limit"):
            fails.append(f"subgroup {name} ECE {row['ece']:.4f} above {criteria.max_subgroup_ece}")
    for name in criteria.must_beat:
        comp = (result.get("comparisons") or {}).get(name) or {}
        if not comp.get("available"):
            fails.append(f"no comparison against {name}")
        elif not comp.get("beaten"):
            fails.append(f"{name} not beaten (delta {comp.get('delta_log_loss')}, ci {comp.get('ci95')})")
    holdout = (result.get("independent_reference") or {}).get("log_loss")
    if holdout and m.get("log_loss") is not None and \
            m["log_loss"] > holdout * (1 + criteria.max_log_loss_degradation):
        fails.append(f"log loss {m['log_loss']:.5f} degrades on the WP-F.3 holdout {holdout:.5f} "
                     f"by more than {criteria.max_log_loss_degradation:.0%}")
    if fails:
        return {"verdict": "FAIL", "fails": sorted(fails), "shortfalls": [],
                "authorises": "nothing; preserve the results and open a new development cycle with a "
                              "fresh independent holdout",
                "statistic": stat}
    support = result.get("support") or {}
    if not support.get("sample_met"):
        shortfalls.append(f"support below the predeclared minimum "
                          f"({support.get('distinct_games')} games, "
                          f"{support.get('distinct_player_games')} player-games, "
                          f"{support.get('days_observed')} days)")
    rate = support.get("capture_rate")
    if rate is not None and rate < criteria.min_capture_rate:
        shortfalls.append(f"capture rate {rate:.3f} below {criteria.min_capture_rate}")
    if not any(row.get("qualified") for row in result.get("tiers_over") or ()):
        shortfalls.append("no probability tier reached its support minimum")
    losing = sorted(name for name, row in (result.get("subgroups") or {}).items()
                    if row.get("qualified") and row.get("beats_reference") is False)
    if losing:
        shortfalls.append(f"qualified subgroups worse than the reference: {losing}")
    if shortfalls:
        return {"verdict": "INCONCLUSIVE", "fails": [], "shortfalls": sorted(shortfalls),
                "authorises": "nothing; keep collecting or widen the window under this same protocol",
                "statistic": stat}
    return {"verdict": "PASS", "fails": [], "shortfalls": [],
            "authorises": ("a reviewed owner decision about whether a probability could ever be shown. "
                           "Not publication by itself, not an Action Pill, and never a quarantined "
                           "threshold."),
            "statistic": stat}


def recommendation(verdicts: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    by: Dict[str, List[str]] = defaultdict(list)
    for stat, v in sorted(verdicts.items()):
        by[v["verdict"]].append(stat)
    out: Dict[str, Any] = {"by_verdict": {k: sorted(v) for k, v in sorted(by.items())},
                           "per_statistic_independence": "a verdict on one statistic authorises no other"}
    if by.get("FAIL"):
        out["next_cycle"] = ("preserve every result and open a new development cycle with a fresh "
                             "independent holdout for " + ", ".join(sorted(by["FAIL"])))
    out["publication"] = "blocked for every statistic; no result here authorises a public forecast"
    return out


def manifest(*, protocol: Mapping[str, Any], protocol_digest: str, freeze: Mapping[str, Any],
             freeze_digest: str, verdicts: Mapping[str, Mapping[str, Any]],
             provenance: Mapping[str, Any]) -> Dict[str, Any]:
    doc = {
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "label": LABEL,
        "result_kind": RESULT_KIND, "prospective": True,
        "protocol_sha256": protocol_digest, "freeze_sha256": freeze_digest,
        "frozen_models": dict(freeze.get("model_artifacts_sha256") or {}),
        "preserved_independent_verdicts": dict((freeze.get("independent_evaluation") or {}).get("verdicts") or {}),
        "verdicts": {s: dict(v) for s, v in sorted(verdicts.items())},
        "recommendation": recommendation(verdicts),
        "published": False, "action_pill_enabled": False,
        "provenance": dict(provenance),
    }
    doc["manifest_sha256"] = sha256(doc)
    return doc
