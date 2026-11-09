"""Step 8D.3F: prospective evaluation protocol (RESEARCH_ONLY). Pure, deterministic, no I/O.

The protocol is a new versioned document. It never edits protocol v2 (step8d-protocol-2), the
8D.1 artifacts or the 8D.1 INCONCLUSIVE verdict. It only scores games whose pregame predictions
were written, immutably, before tip-off.

This module holds:
  * the protocol document and its canonical SHA-256;
  * structural validation of the document;
  * timing checks (every input timestamp < record creation < actual tip-off);
  * population rules (verified roster candidates; identical paired populations);
  * outcome labelling (24 h settle delay; absence from a box score is never a DNP by itself);
  * metrics, the game-clustered paired bootstrap and the GO / NO_GO / INCONCLUSIVE rule;
  * fail-closed monitoring checks.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

VERSION = "prospective-protocol-1"
LABEL = "RESEARCH_ONLY"
SUPERSEDES_NOTHING = "step8d-protocol-2 stays frozen; its 8D.1 verdict (INCONCLUSIVE) is final and unchanged"

WINDOWS = ("T-90", "T-30")
PRIMARY_WINDOW = "T-90"
WINDOW_LEAD = {"T-90": timedelta(minutes=90), "T-30": timedelta(minutes=30)}
WINDOW_TOLERANCE = timedelta(minutes=10)
SETTLE_DELAY = timedelta(hours=24)
MIN_OBSERVATION_DAYS = 42
TARGET_OBSERVATIONS = 4000
MAX_OBSERVATION_DAYS = 84
CAPTURE_RATE_MIN = 0.95
ECE_MAX = 0.03
DECILE_GAP_MAX = 0.10
SUBGROUP_DEGRADATION_MAX = 0.05
RELIABLE_N = 200
COVERAGE_LEVELS = (0.5, 0.8, 0.9)
COVERAGE_TOLERANCE = 0.03
BOOTSTRAP_REPS = 2000
BOOTSTRAP_SEED = 8036
STATS = ("minutes", "pts", "reb", "ast")
INTERVAL_METHOD = "frozen_val_early_abs_conformal"

LABELS = ("played", "dnp", "unknown", "pending", "excluded_postponed")


# --------------------------------------------------------------------------- document


def build_protocol(frozen_inputs: Dict[str, Any]) -> Dict[str, Any]:
    """The full prospective protocol. `frozen_inputs` holds hashes measured from disk by the script."""
    return {
        "version": VERSION,
        "label": LABEL,
        "status": "frozen before any prospective game is scored",
        "relationship_to_8d1": SUPERSEDES_NOTHING,
        "scope": ("Prospective, pregame-timestamped comparison of the frozen 8C LightGBM pipeline against the "
                  "frozen 8B baseline pipeline on NBA games played after this protocol's hash is recorded. "
                  "Nothing is published; predictions stay private research records."),
        "frozen_inputs": frozen_inputs,
        "models": {
            "challenger": "8C pipeline: 8C.3 lightgbm_none P(play) x conditional (8C.1 minutes median; 8C.2 l2_full PTS/REB/AST)",
            "reference": "8B pipeline: logistic P(play) x minutes_l5, pts_l10, reb_rate_l10_x_minutes, ast_rate_l10_x_minutes",
            "rules": ["no retraining, retuning, recalibration or refitting during or after the window",
                      "any change to a model, feature schema, calibrator or interval offset ends this protocol; "
                      "a new protocol version and a new window are required",
                      "both pipelines are scored only from values written in the immutable pregame record"],
        },
        "windows": {
            "names": list(WINDOWS), "primary": PRIMARY_WINDOW,
            "secondary_note": "T-30 is analysed separately with the same rules and reported; it does not enter the decision",
            "target": "scheduled tip-off minus the lead (90 or 30 minutes)",
            "tolerance_minutes": WINDOW_TOLERANCE.total_seconds() / 60,
            "missed_window": "no record is back-filled or replayed into the prospective population; the window is "
                             "counted as missed and lowers the capture rate",
        },
        "population": {
            "game_eligible": ["NBA regular season, play-in or playoff game (preseason, All-Star and exhibitions excluded)",
                              "scheduled tip-off later than the protocol freeze time",
                              "not postponed, suspended or cancelled; a rescheduled game is a new game only if new snapshots are taken before its new tip-off",
                              "final status confirmed after the settle delay"],
            "candidate_eligible": ["team_membership == verified_pregame_roster in the snapshot",
                                   "record provenance.mode == pregame and provenance.authentic_pregame == true",
                                   "every timing check passes",
                                   "record and snapshot hashes verify",
                                   "outcome label is played or dnp (unknown, pending and excluded_postponed are never scored)"],
            "abstentions": "a candidate the record abstains on is counted per abstention reason and excluded from scoring; "
                           "the abstention rate is reported overall and per reason",
            "paired_rule": "for each endpoint the scored set is the keys (game, athlete, window) for which BOTH pipelines "
                           "have a value in the record; the two key sets must be identical before any metric is computed, "
                           "otherwise the endpoint is not scored and the decision gate fails",
            "players_absent_from_box_score": "never labelled DNP from absence alone; see outcomes",
        },
        "sample": {
            "min_observation_days": MIN_OBSERVATION_DAYS,
            "target_observations": TARGET_OBSERVATIONS,
            "max_observation_days": MAX_OBSERVATION_DAYS,
            "observation_unit": "a scored participation row in the primary window",
            "stopping_rule": ("one analysis only, after the first day on which both the day count and the observation "
                              "count are met (counts only; no metric is looked at before then). If the target is not met "
                              "by max_observation_days the analysis runs once and the verdict can be at best INCONCLUSIVE"),
        },
        "outcomes": {
            "settle_delay_hours": SETTLE_DELAY.total_seconds() / 3600,
            "rule": "labels are finalized no earlier than game end + 24 h, from a fresh read-only retrieval",
            "labels": {
                "played": "the athlete has a box-score row for this game with a positive or verified-zero minutes value",
                "dnp": "authoritative evidence only: a box-score row flagged did-not-play, or the official inactive list",
                "unknown": "no box-score row and no authoritative DNP evidence; excluded from scoring and reported",
                "pending": "game not final, or settle delay not elapsed",
                "excluded_postponed": "game postponed, suspended or cancelled",
            },
            "unconditional_outcome": "the stat if played, 0 if dnp",
            "storage": "outcomes/<game>/<finalized stamp>.json, O_EXCL + 0444, own SHA-256, referencing the record SHA-256s; "
                       "outcome files never contain prediction values and prediction records are never edited",
            "corrections": "if a later retrieval differs, a new outcome file is written; the analysis uses the latest "
                           "outcome file finalized before the analysis date and reports every difference",
        },
        "timing": {
            "rule": ("every feature timestamp (warehouse fetched_at maximum, history usable-until), every source "
                     "retrieval timestamp and the model inference timestamp must be strictly earlier than the record's "
                     "creation time, and the record creation time must be strictly earlier than the actual tip-off"),
            "actual_tipoff": "earliest of the scheduled tip-off and the first play-by-play wall clock, when available",
            "violation": "the record is excluded from the prospective population and counted as a timing failure",
        },
        "metrics": {
            "participation": {"primary": "log loss", "secondary": ["Brier", "ECE (10 equal-width bins)", "AUC", "reliability table"]},
            "unconditional": {"primary": "RMSE (minutes, PTS, REB, AST)", "secondary": ["MAE", "bias", "decile calibration"]},
            "conditional": {"minutes": "MAE (median model)", "pts_reb_ast": "RMSE"},
            "intervals": {"method": INTERVAL_METHOD, "levels": list(COVERAGE_LEVELS),
                          "construction": "conditional point prediction + frozen 8D.2 offsets (hash-pinned), evaluated on played rows",
                          "tolerance": COVERAGE_TOLERANCE, "secondary": ["mean width", "interval score"]},
        },
        "subgroups": {
            "groups": ["home/away", "back-to-back", "low vs rotation minutes (L10 < 15)", "DNP in last 10 (0, 1-3, 4+)",
                       "team changed in last 10", "ESPN injury status (none, Day-To-Day, Questionable/Doubtful, Out)",
                       "season type", "window (T-90, T-30)"],
            "reliable_min_n": RELIABLE_N,
        },
        "uncertainty": {"method": "paired bootstrap resampling whole games", "reps": BOOTSTRAP_REPS,
                        "seed": BOOTSTRAP_SEED, "interval": "95% percentile",
                        "difference": "LightGBM minus 8B (negative is better)"},
        "decision": {
            "order": "NO_GO first, then GO; anything else is INCONCLUSIVE",
            "gates": ["protocol hash recorded before the first scored game",
                      "frozen model, schema and offset hashes equal frozen_inputs in every record",
                      "capture rate >= 0.95 of eligible game-windows in the primary window",
                      "no unresolved timing violation among scored records",
                      "paired populations identical for every endpoint",
                      "sample target met (otherwise at most INCONCLUSIVE)"],
            "NO_GO": ["any gate other than the sample target fails", "any primary endpoint is worse",
                      "participation log loss is not better"],
            "GO": ["every gate passes", "participation log loss is better", "no primary endpoint is worse",
                   "at least 3 of the 4 unconditional RMSE endpoints are better", f"participation ECE <= {ECE_MAX}",
                   f"every stat's max decile gap <= {DECILE_GAP_MAX} x mean observed",
                   f"no reliable subgroup degrades RMSE by more than {SUBGROUP_DEGRADATION_MAX:.0%}",
                   f"80% interval coverage within +/-{COVERAGE_TOLERANCE} of nominal overall for every stat"],
            "endpoint_states": {"better": "upper bound < 0", "worse": "lower bound > 0", "not_shown": "otherwise"},
        },
        "fail_closed": {
            "incomplete_roster": "no record for that team; logged",
            "stale_history": "abstain (own_team_history_*); never predicted from stale features",
            "quarantine_exception": "affected team and its opponents' PTS/REB/AST abstain until a reviewed manifest entry exists",
            "missed_window": "counted as missed; never back-filled",
            "source_failure": "no snapshot or record is written; logged with the source and error class",
            "hash_mismatch": "run aborts before inference",
        },
        "rules": ["every metric is reported, including failures", "no sportsbook data as an input",
                  "no public predictions; records stay in private research storage",
                  "a bug found after the analysis is reported with both results; nothing is re-selected"],
    }


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def protocol_sha256(protocol: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(protocol).encode()).hexdigest()


_REQUIRED_FROZEN = ("protocol_v2_sha256", "model_files_sha256", "feature_schemas_sha256", "interval_offsets",
                    "baseline_selection")


def validate_protocol(p: Mapping[str, Any]) -> List[str]:
    """Structural errors; an empty list means the document is valid."""
    errors: List[str] = []
    if p.get("version") != VERSION:
        errors.append("version")
    if p.get("label") != LABEL:
        errors.append("label")
    fi = p.get("frozen_inputs") or {}
    for k in _REQUIRED_FROZEN:
        if not fi.get(k):
            errors.append(f"frozen_inputs.{k}")
    for name, sha in (fi.get("model_files_sha256") or {}).items():
        if not (isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)):
            errors.append(f"frozen_inputs.model_files_sha256.{name}")
    offs = fi.get("interval_offsets") or {}
    for s in STATS:
        for lvl in COVERAGE_LEVELS:
            o = (offs.get(s) or {}).get(str(lvl))
            if not (isinstance(o, list) and len(o) == 2 and o[0] <= 0 <= o[1]):
                errors.append(f"frozen_inputs.interval_offsets.{s}.{lvl}")
    w = p.get("windows") or {}
    if tuple(w.get("names") or ()) != WINDOWS or w.get("primary") != PRIMARY_WINDOW:
        errors.append("windows")
    s = p.get("sample") or {}
    if s.get("min_observation_days") != MIN_OBSERVATION_DAYS or s.get("target_observations") != TARGET_OBSERVATIONS:
        errors.append("sample")
    if (p.get("outcomes") or {}).get("settle_delay_hours") != 24:
        errors.append("outcomes.settle_delay_hours")
    for k in ("NO_GO", "GO", "gates"):
        if not (p.get("decision") or {}).get(k):
            errors.append(f"decision.{k}")
    return errors


# --------------------------------------------------------------------------- timing


def parse(ts: str) -> datetime:
    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {ts}")
    return t.astimezone(timezone.utc)


def actual_tipoff(scheduled: str, first_play_wallclock: Optional[str] = None) -> datetime:
    t = parse(scheduled)
    return min(t, parse(first_play_wallclock)) if first_play_wallclock else t


def record_timestamps(record: Mapping[str, Any], snapshot: Mapping[str, Any]) -> Dict[str, Optional[str]]:
    """Every input timestamp a record depends on, keyed by a stable name."""
    out: Dict[str, Optional[str]] = {
        "inference": record.get("inferred_at_utc"),
        "feature_history_usable_until": record.get("history_usable_until_utc"),
        "feature_warehouse_latest_fetched_at": (record.get("runtime") or {}).get("warehouse_latest_fetched_at"),
        "snapshot_captured": snapshot.get("captured_at_utc"),
    }
    for name, src in sorted((snapshot.get("sources") or {}).items()):
        out[f"source:{name}"] = (src or {}).get("retrieved_at")
    topup = (record.get("runtime") or {}).get("topup") or {}
    for gid, src in sorted((topup.get("sources") or {}).items()):
        out[f"topup_source:{gid}"] = (src or {}).get("retrieved_at")
    return out


def timing_violations(record: Mapping[str, Any], snapshot: Mapping[str, Any], tipoff: datetime) -> List[str]:
    """Strict ordering: every input < record creation < actual tip-off. Missing values fail closed."""
    v: List[str] = []
    created_s = record.get("record_created_at_utc")
    if not created_s:
        return ["record_created_at_missing"]
    created = parse(created_s)
    if not created < tipoff:
        v.append("record_created_not_before_tipoff")
    for name, ts in record_timestamps(record, snapshot).items():
        if ts is None:
            v.append(f"{name}:missing")
            continue
        t = parse(ts)
        if not t < created:
            v.append(f"{name}:not_before_record_creation")
        if not t < tipoff:
            v.append(f"{name}:not_before_tipoff")
    return v


def window_ok(window: str, scheduled_tipoff: datetime, captured: datetime) -> bool:
    target = scheduled_tipoff - WINDOW_LEAD[window]
    return abs(captured - target) <= WINDOW_TOLERANCE and captured < scheduled_tipoff


# --------------------------------------------------------------------------- outcomes


@dataclass(frozen=True)
class Evidence:
    game_status: str                       # "final", "in_progress", "scheduled", "postponed", "cancelled", "suspended"
    game_end_utc: Optional[str]
    team_box_complete: bool
    box_row: Optional[Mapping[str, Any]]   # {"minutes": float, "did_not_play": bool} or None
    official_inactive: Optional[bool]      # True only from the official NBA inactive list; None = not available


def label(e: Evidence, now: datetime) -> str:
    if e.game_status in ("postponed", "cancelled", "suspended"):
        return "excluded_postponed"
    if e.game_status != "final" or not e.game_end_utc or now < parse(e.game_end_utc) + SETTLE_DELAY:
        return "pending"
    if e.box_row is not None:
        if e.box_row.get("did_not_play"):
            return "dnp"
        m = e.box_row.get("minutes")
        return "played" if m is not None and m >= 0 else "unknown"
    if not e.team_box_complete:
        return "unknown"
    if e.official_inactive is True:
        return "dnp"
    return "unknown"                       # absent from the box score is NOT evidence of a DNP


def outcome_record(game_id: str, game_end_utc: str, finalized_at: datetime, labels: Mapping[str, Mapping[str, Any]],
                   record_shas: Sequence[str], sources: Mapping[str, Any]) -> Dict[str, Any]:
    if finalized_at < parse(game_end_utc) + SETTLE_DELAY:
        raise ValueError("outcome finalized before the 24 h settle delay")
    forbidden = {"predictions", "participation_probability", "conditional_on_playing", "availability_adjusted"}
    for k, row in labels.items():
        if forbidden & set(row):
            raise ValueError(f"outcome row {k} carries prediction fields")
        if row.get("label") not in LABELS:
            raise ValueError(f"bad label for {k}")
    rec = {"schema_version": "prospective-outcome-1", "label": LABEL, "game_id": game_id,
           "game_end_utc": game_end_utc, "finalized_at_utc": finalized_at.astimezone(timezone.utc).isoformat(),
           "prediction_record_sha256": sorted(record_shas), "sources": dict(sources),
           "players": {k: dict(v) for k, v in sorted(labels.items())}}
    rec["outcome_sha256"] = hashlib.sha256(canonical(rec).encode()).hexdigest()
    return rec


# --------------------------------------------------------------------------- populations

Key = Tuple[str, str, str]   # (game_id, athlete_id, window)


def candidate_eligible(player: Mapping[str, Any], record: Mapping[str, Any], timing: Sequence[str],
                       outcome_label: str) -> Tuple[bool, str]:
    prov = record.get("provenance") or {}
    if prov.get("mode") != "pregame" or prov.get("authentic_pregame") is not True:
        return False, "not_authentic_pregame"
    if timing:
        return False, "timing_violation"
    if any(r.startswith("team_membership_") for r in player.get("abstention_reasons") or []):
        return False, "not_verified_roster"
    if outcome_label not in ("played", "dnp"):
        return False, f"outcome_{outcome_label}"
    if player.get("status") != "predicted":
        return False, "abstained"
    return True, "eligible"


def paired_keys(challenger: Mapping[Key, Optional[float]], reference: Mapping[Key, Optional[float]]) -> List[Key]:
    """Keys with a value for both pipelines. Raises if the two eligible sets differ."""
    a = {k for k, x in challenger.items() if x is not None and math.isfinite(x)}
    b = {k for k, x in reference.items() if x is not None and math.isfinite(x)}
    if a != b:
        raise PopulationMismatch(f"{len(a - b)} challenger-only, {len(b - a)} reference-only keys")
    return sorted(a)


class PopulationMismatch(ValueError):
    pass


# --------------------------------------------------------------------------- metrics


def log_loss(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-15, 1 - 1e-15)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    idx = np.minimum((p * bins).astype(int), bins - 1)
    return float(sum(abs(y[idx == b].mean() - p[idx == b].mean()) * (idx == b).sum()
                     for b in range(bins) if (idx == b).any()) / len(y))


def decile_gap(y: np.ndarray, pred: np.ndarray) -> float:
    """max |mean predicted - mean observed| over prediction deciles, as a fraction of the mean outcome."""
    order = np.argsort(pred, kind="stable")
    gaps = [abs(pred[g].mean() - y[g].mean()) for g in np.array_split(order, 10) if len(g)]
    m = y.mean()
    return float(max(gaps) / m) if m > 0 else float("inf")


def coverage(y: np.ndarray, point: np.ndarray, offsets: Sequence[float]) -> float:
    lo, hi = point + offsets[0], point + offsets[1]
    return float(((y >= lo) & (y <= hi)).mean())


def paired_bootstrap(games: Sequence[str], loss_a: np.ndarray, loss_b: np.ndarray, *, root: bool = False,
                     reps: int = BOOTSTRAP_REPS, seed: int = BOOTSTRAP_SEED) -> Dict[str, Any]:
    """d = metric(a) - metric(b), game-clustered. `root=True` takes sqrt of the mean (RMSE from squared errors)."""
    games = np.asarray(games)
    uniq, inv = np.unique(games, return_inverse=True)
    sa = np.bincount(inv, weights=loss_a, minlength=len(uniq))
    sb = np.bincount(inv, weights=loss_b, minlength=len(uniq))
    n = np.bincount(inv, minlength=len(uniq)).astype(float)
    f = np.sqrt if root else (lambda x: x)
    point = float(f(sa.sum() / n.sum()) - f(sb.sum() / n.sum()))
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(uniq), size=(reps, len(uniq)))
    c = np.stack([np.bincount(r, minlength=len(uniq)) for r in draws]).astype(float)
    nn = c @ n
    d = f((c @ sa) / nn) - f((c @ sb) / nn)
    lo, hi = np.percentile(d, [2.5, 97.5])
    return {"point": point, "ci95": [float(lo), float(hi)], "state": endpoint_state(float(lo), float(hi))}


def endpoint_state(lo: float, hi: float) -> str:
    if hi < 0:
        return "better"
    if lo > 0:
        return "worse"
    return "not_shown"


# --------------------------------------------------------------------------- decision


@dataclass
class Evaluation:
    gates: Dict[str, bool]                      # every gate except the sample target
    sample_met: bool
    participation_log_loss: str                 # endpoint state
    unconditional_rmse: Dict[str, str]          # stat -> endpoint state
    participation_ece: float
    decile_gaps: Dict[str, float]               # stat -> gap fraction (LightGBM)
    subgroup_degradation: Dict[str, float]      # "<stat>|<group>" -> relative RMSE change, reliable groups only
    coverage_80: Dict[str, float]               # stat -> observed 80% coverage


def decide(e: Evaluation) -> Dict[str, Any]:
    states = [e.participation_log_loss, *e.unconditional_rmse.values()]
    no_go = [g for g, ok in e.gates.items() if not ok]
    no_go += [f"{s} RMSE worse" for s, st in e.unconditional_rmse.items() if st == "worse"]
    if e.participation_log_loss != "better":
        no_go.append(f"participation log loss {e.participation_log_loss}")
    if no_go:
        return {"verdict": "NO_GO", "reasons": no_go}
    missing = []
    if not e.sample_met:
        missing.append("sample target not met")
    if "worse" in states:
        missing.append("a primary endpoint is worse")
    if sum(st == "better" for st in e.unconditional_rmse.values()) < 3:
        missing.append("fewer than 3 of 4 unconditional RMSE endpoints better")
    if e.participation_ece > ECE_MAX:
        missing.append("participation ECE above threshold")
    missing += [f"{s} decile gap above threshold" for s, g in e.decile_gaps.items() if g > DECILE_GAP_MAX]
    missing += [f"subgroup {k} degraded" for k, r in e.subgroup_degradation.items() if r > SUBGROUP_DEGRADATION_MAX]
    missing += [f"{s} 80% coverage out of tolerance" for s, c in e.coverage_80.items()
                if abs(c - 0.8) > COVERAGE_TOLERANCE]
    if missing:
        return {"verdict": "INCONCLUSIVE", "reasons": missing}
    return {"verdict": "GO", "reasons": []}


def sample_met(days_observed: int, observations: int) -> bool:
    return days_observed >= MIN_OBSERVATION_DAYS and observations >= TARGET_OBSERVATIONS


def analysis_due(days_observed: int, observations: int) -> bool:
    return sample_met(days_observed, observations) or days_observed >= MAX_OBSERVATION_DAYS


# --------------------------------------------------------------------------- monitoring


def monitor(day: Mapping[str, Any]) -> List[str]:
    """Fail-closed alerts for one day's run summary. Empty list = healthy."""
    alerts: List[str] = []
    eligible = day.get("eligible_game_windows", 0)
    captured = day.get("captured_game_windows", 0)
    if eligible and captured / eligible < CAPTURE_RATE_MIN:
        alerts.append(f"capture_rate {captured}/{eligible} below {CAPTURE_RATE_MIN}")
    for k in ("incomplete_rosters", "stale_history_teams", "quarantined_games", "source_failures",
              "timing_violations", "hash_mismatches"):
        if day.get(k):
            alerts.append(f"{k}: {day[k]}")
    if day.get("hash_mismatches") or day.get("timing_violations"):
        alerts.append("HALT: stop the run until reviewed")
    return alerts
