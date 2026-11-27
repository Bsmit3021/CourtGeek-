"""Step 8D.3B task 4: prospective scorer for prospective-protocol-1. RESEARCH_ONLY.

    # operational status only: counts, capture, timing, hashes, days -- NO accuracy metric
    .venv/bin/python -m backend.scripts.research_prospective_score status --store STORE \
        --eligible-games FILE --freeze-utc ISO --as-of ISO

    # the ONE permitted analysis; refused unless prospective_protocol.analysis_due() and no analysis exists
    .venv/bin/python -m backend.scripts.research_prospective_score analyze --store STORE \
        --eligible-games FILE --freeze-utc ISO --as-of ISO

Inputs are files only: immutable pregame records (predictions/<game>/<window>/*.json), outcome files
(outcomes/<game>/*.json, prospective-outcome-1) and the list of eligible games the collector saw
(`--eligible-games`: [{"game_id", "scheduled_tipoff_utc", "season_type"}]). The decision rule, metric
functions, bootstrap and thresholds are the frozen ones in `prospective_protocol`; nothing is tuned.

Record schema: protocol-1 names `pregame-prediction-2` as the minimum required record. A v5 record
carries every v2 field (record creation time, 8B values) plus intervals and sealed warehouse
provenance, so accepting ONLY verified v5 records is a stricter subset of the protocol's rule, not a
change to it. Older records are excluded and their windows count as not captured.

Dual stream: `observations()` (Stream B, integrity) admits or excludes each (game, athlete, window) key and
carries only keys, hashes, provenance, tip-off, label presence, participation label and eligibility.
`status` uses Stream B only. `accuracy_rows()` (Stream A) attaches model, 8B and outcome values to the
admitted keys and is called only by `analyze`, after every existing gate.

Exit codes: 0 done, 2 usage, 3 refused (incl. analysis not yet authorized), 4 analysis already run,
5 integrity failure (HALT).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.scripts import research_prospective_outcomes as po  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import prospective_protocol as pp  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402

VERSION = "prospective-score-8d3b.1"
PROTOCOL_DIR = ROOT / "backend/data/research/prospective/protocol-1"
EXIT_OK, EXIT_REFUSED, EXIT_ALREADY, EXIT_INTEGRITY = 0, 3, 4, 5
ELIGIBLE_SEASON_TYPES = {2: "regular", 3: "playoffs", 5: "play_in"}
SCORED_LABELS = ("played", "dnp")
LGBM_UNCOND = {"minutes": "minutes_median_x_p_play", "pts": "pts_x_p_play", "reb": "reb_x_p_play", "ast": "ast_x_p_play"}
B8_UNCOND = {st: f"{pi.BASELINE_NAMES[st]}_x_p_play" for st in pp.STATS}
#: The four subgroups read from each player's sealed `subgroup_labels` (pregame-subgroup-labels-1). A row
#: without them is `missing_label`; a record field with no value is `indeterminate`. Neither is approximated.
LABEL_SUBGROUPS = ("back-to-back", "low vs rotation minutes (L10 < 15)", "DNP in last 10 (0, 1-3, 4+)",
                   "team changed in last 10")
SUBGROUPS_UNAVAILABLE = LABEL_SUBGROUPS          # name kept: these were unavailable before task 2
MISSING_LABEL, INDETERMINATE, INVALID_LABEL = "missing_label", "indeterminate", "invalid_label"
#: Not levels of a subgroup but the absence or corruption of its evidence. They are counted and they
#: block the subgroup from being evaluated, yet they never form a statistical level: no degradation
#: ratio is computed from them, so malformed metadata can never read as a degraded subgroup of players.
#: `indeterminate` is NOT here -- it is a defined level of the label schema and real evidence.
NON_EVIDENCE_LEVELS = (INVALID_LABEL, MISSING_LABEL)

#: The four label subgroups are CLOSED categories: exactly the levels `pregame_inference.subgroup_labels()`
#: can write, `indeterminate` included (an explicit "not determinable", which is evidence and is kept).
#: Anything else is malformed evidence, never a level of its own and never a scored subgroup.
LABEL_LEVELS = {"back_to_back": ("back_to_back", "rested", INDETERMINATE),
                "low_minutes_l10": ("low", "rotation", INDETERMINATE),
                "dnp_l10": ("0", "1-3", "4+", INDETERMINATE),
                "team_changed_l10": ("changed", "same", INDETERMINATE)}


def label_of(player: Dict[str, Any], key: str) -> str:
    """The raw sealed label, or MISSING_LABEL when the block is absent or was never assembled."""
    sl = player.get("subgroup_labels") or {}
    if sl.get("schema") != "pregame-subgroup-labels-1" or sl.get("status") != "assembled":
        return MISSING_LABEL
    v = (sl.get("labels") or {}).get(key)
    return v if isinstance(v, str) and v else MISSING_LABEL


def scoring_label(player: Dict[str, Any], key: str) -> str:
    """The label as the subgroup analysis may use it: outside the closed category it is INVALID_LABEL.

    Neither MISSING_LABEL nor INVALID_LABEL is a level, so neither can reach the reliability floor and
    neither lets its subgroup count as evaluated. `indeterminate` stays explicit and is preserved.
    """
    raw = label_of(player, key)
    if raw == MISSING_LABEL:
        return MISSING_LABEL
    return raw if raw in LABEL_LEVELS[key] else INVALID_LABEL


def label_presence(player: Dict[str, Any]) -> Dict[str, Any]:
    """Stream B: are this player's sealed subgroup labels present and inside their closed categories?"""
    levels = {k: label_of(player, k) for k in LABEL_LEVELS}
    missing = sorted(k for k, v in levels.items() if v == MISSING_LABEL)
    invalid = sorted(k for k, v in levels.items() if v != MISSING_LABEL and v not in LABEL_LEVELS[k])
    return {"status": "missing" if missing else "invalid" if invalid else "present",
            "missing": missing, "invalid": invalid, "levels": levels}
#: Every protocol-1 subgroup (exact text) -> the scorer group that evaluates it. None = not evaluable from
#: v5 records; WINDOW_DIAGNOSTIC = the protocol's own windows rule keeps T-30 out of the decision.
#: A protocol entry missing from this map is treated as not evaluated (fail-closed).
WINDOW_DIAGNOSTIC = "window_diagnostic"
PROTOCOL_SUBGROUPS = {
    "home/away": "home",
    "season type": "season_type",
    "ESPN injury status (none, Day-To-Day, Questionable/Doubtful, Out)": "espn_injury_status",
    "back-to-back": "back_to_back",
    "low vs rotation minutes (L10 < 15)": "low_minutes_l10",
    "DNP in last 10 (0, 1-3, 4+)": "dnp_l10",
    "team changed in last 10": "team_changed_l10",
    "window (T-90, T-30)": WINDOW_DIAGNOSTIC,
}
#: The protocol's injury-status levels: none, Day-To-Day, Questionable/Doubtful, Out. Anything else is
#: kept as its own "unmapped:" level and reported, never folded into a protocol level.
INJURY_LEVELS = {None: "none", "": "none", "Day-To-Day": "Day-To-Day", "Questionable": "Questionable/Doubtful",
                 "Doubtful": "Questionable/Doubtful", "Out": "Out"}


def injury_level(raw: Optional[str]) -> str:
    return INJURY_LEVELS.get(raw, f"unmapped:{raw}")


class Refused(Exception):
    def __init__(self, status: str, reason: str, *, code: int = EXIT_REFUSED):
        super().__init__(f"{status}: {reason}")
        self.status, self.reason, self.code = status, reason, code


# --------------------------------------------------------------------------- loading + verification


def load_protocol(d: Path = PROTOCOL_DIR) -> Tuple[Dict[str, Any], str]:
    p = json.loads((d / "protocol.json").read_text())
    sha = pp.protocol_sha256(p)
    if sha != (d / "PROTOCOL_SHA256").read_text().strip():
        raise Refused("integrity_failure", "protocol hash does not verify", code=EXIT_INTEGRITY)
    return p, sha


def record_checks(rec: Dict[str, Any], protocol: Dict[str, Any], protocol_sha: str) -> List[str]:
    """Why a record may not be scored. Empty = admissible (schema, seal, hashes, timing, provenance)."""
    # v6 is v5 plus a threshold_probabilities block (WP-F.3B). Everything protocol-1 scores
    # is present and unchanged in a v6 record, so accepting it widens nothing and narrows
    # nothing: a v5 record still scores exactly as before.
    if rec.get("schema_version") not in (pi.RECORD_SCHEMA, pi.THRESHOLD_RECORD_SCHEMA):
        return [f"schema_{rec.get('schema_version')}"]
    if not pi.verify_record(rec):
        return ["record_does_not_verify"]
    errs = []
    fi = protocol["frozen_inputs"]
    fm = rec.get("frozen_models") or {}
    if fm.get("hashes") != fi["model_files_sha256"] or fm.get("model_hashes_match_protocol") is not True:
        errs.append("model_hash_mismatch")
    if not fm.get("input_names_match_schema") or not all(fm["input_names_match_schema"].values()) \
            or fm.get("postgame_lag_matches") is not True:
        errs.append("feature_schema_mismatch")
    ic = rec.get("interval_calibration") or {}
    if ic.get("artifact_sha256") != fi["interval_source_sha256"] or ic.get("prospective_protocol_sha256") != protocol_sha \
            or ic.get("method") != pp.INTERVAL_METHOD:
        errs.append("interval_hash_mismatch")
    prov = rec.get("provenance") or {}
    if prov.get("mode") != "pregame" or prov.get("authentic_pregame") is not True:
        errs.append("not_authentic_pregame")
    return errs


def timing_errors(rec: Dict[str, Any]) -> List[str]:
    """Stored violations plus a fresh re-check against the scheduled tip-off (fail-closed)."""
    tip = pp.actual_tipoff(rec["game"]["scheduled_tipoff_utc"])
    errs = list(rec.get("timing_violations") or [])
    try:
        errs += pi.timing_violations(rec["timing"], rec["record_created_at_utc"], tip)
    except (KeyError, TypeError, ValueError) as exc:
        errs.append(f"timing_unreadable:{exc}")
    snap = rec.get("snapshot") or {}
    try:
        if not pp.window_ok(snap["window"], tip, snaps.parse_time(snap["captured_at_utc"])):
            errs.append("snapshot_outside_window")
    except (KeyError, ValueError) as exc:
        errs.append(f"window_unreadable:{exc}")
    return sorted(set(errs))


def load_records(store: Path, protocol, protocol_sha) -> Dict[str, Any]:
    """{(game, window): record}. One record per game-window: the earliest created; extras are reported."""
    chosen: Dict[Tuple[str, str], Dict[str, Any]] = {}
    report = {"files": 0, "excluded": defaultdict(int), "duplicate_windows": [], "timing_violations": [],
              "hash_mismatches": []}
    for f in sorted((Path(store) / "predictions").glob("*/*/*.json")):
        report["files"] += 1
        try:
            rec = json.loads(f.read_text())
        except (OSError, ValueError):
            report["excluded"]["unreadable"] += 1
            report["hash_mismatches"].append(f.name)
            continue
        errs = record_checks(rec, protocol, protocol_sha)
        if errs:
            for e in errs:
                report["excluded"][e] += 1
            if any(e in ("record_does_not_verify", "model_hash_mismatch", "feature_schema_mismatch",
                         "interval_hash_mismatch") for e in errs):
                report["hash_mismatches"].append(f"{f.parent.parent.name}/{f.parent.name}/{f.name}")
            continue
        t = timing_errors(rec)
        key = (str(rec["game"]["game_id"]), rec["snapshot"]["window"])
        if t:
            report["excluded"]["timing_violation"] += 1
            report["timing_violations"].append({"game_window": "/".join(key), "violations": t})
            continue
        if key in chosen:
            report["duplicate_windows"].append("/".join(key))
            if rec["record_created_at_utc"] >= chosen[key]["record_created_at_utc"]:
                continue
        chosen[key] = rec
    report["excluded"] = dict(report["excluded"])
    return {"records": chosen, "report": report}


def load_outcomes(store: Path, as_of: datetime) -> Dict[str, Any]:
    """Latest verified outcome file per game finalized at or before `as_of`; corrections are reported."""
    out, corrections, bad = {}, {}, []
    for d in sorted((Path(store) / "outcomes").glob("*")):
        files = []
        for f in sorted(d.glob("*.json")):
            try:
                o = json.loads(f.read_text())
            except (OSError, ValueError):
                bad.append(f"{d.name}/{f.name}")
                continue
            if not po.verify_outcome(o) or o.get("game_id") != d.name:
                bad.append(f"{d.name}/{f.name}")
                continue
            if snaps.parse_time(o["finalized_at_utc"]) <= as_of:
                files.append(o)
        if files:
            files.sort(key=lambda o: o["finalized_at_utc"])
            out[d.name] = files[-1]
            if len(files) > 1:
                corrections[d.name] = {"files": len(files), "changed_athletes": sorted(
                    a for a in files[-1]["players"] if files[0]["players"].get(a) != files[-1]["players"][a])}
    return {"outcomes": out, "corrections": corrections, "invalid": bad}


# --------------------------------------------------------------------------- population


def eligible_games(path: Path, freeze: datetime, as_of: datetime) -> Dict[str, Dict[str, Any]]:
    games = {}
    for g in json.loads(Path(path).read_text()):
        tip = snaps.parse_time(g["scheduled_tipoff_utc"])
        if int(g.get("season_type", 0)) in ELIGIBLE_SEASON_TYPES and freeze < tip <= as_of:
            games[str(g["game_id"])] = {**g, "tip": tip}
    return games


#: A scheduled time that moved by more than this between the record and the outcome is a rescheduled
#: game: protocol-1 makes it a new game only with new snapshots, so the old records are not scored.
RESCHEDULE_TOLERANCE = timedelta(hours=6)


def tipoff_check(rec: Dict[str, Any], outcome: Dict[str, Any]) -> Dict[str, Any]:
    """Protocol-1 actual tip-off for one record: earliest of scheduled and first play, "when available".

    ok=False excludes the record (never a silent fallback):
      actual_tipoff_evidence_missing | actual_tipoff_evidence_invalid | actual_tipoff_contradictory |
      game_rescheduled | created_after_actual_tipoff | timing_violation_at_actual_tipoff
    "unavailable" evidence (no play wall clock anywhere) uses the scheduled time as the protocol allows,
    and is flagged `fallback_scheduled`.
    """
    ev = (outcome.get("sources") or {}).get("actual_tipoff")
    rec_sched = snaps.parse_time(rec["game"]["scheduled_tipoff_utc"])
    out: Dict[str, Any] = {"game_id": str(rec["game"]["game_id"]), "window": rec["snapshot"]["window"],
                           "record_scheduled_utc": snaps.iso(rec_sched), "flags": []}
    if not isinstance(ev, dict):
        return {**out, "ok": False, "reason": "actual_tipoff_evidence_missing"}
    try:
        if str(ev.get("game_id")) != out["game_id"] or ev.get("source_payload_sha256") != \
                ((outcome.get("sources") or {}).get("summary") or {}).get("payload_sha256"):
            raise ValueError("evidence does not belong to this outcome's source")
        ev_sched = snaps.parse_time(ev["scheduled_tipoff_utc"])
        snaps.parse_time(ev["source_retrieved_at"])
        first = snaps.parse_time(ev["first_play_wallclock_utc"]) if ev.get("first_play_wallclock_utc") else None
        if ev.get("status") not in ("verified", "unavailable", "contradictory") or \
                (ev["status"] == "verified" and first is None) or (ev["status"] == "unavailable" and first is not None):
            raise ValueError(f"status {ev.get('status')!r}")
    except (KeyError, TypeError, ValueError) as exc:
        return {**out, "ok": False, "reason": "actual_tipoff_evidence_invalid", "detail": str(exc)}
    out.update(evidence_status=ev["status"], evidence_scheduled_utc=snaps.iso(ev_sched),
               first_play_utc=snaps.iso(first) if first else None)
    if ev["status"] == "contradictory":
        return {**out, "ok": False, "reason": "actual_tipoff_contradictory", "detail": ev.get("reason")}
    if ev_sched != rec_sched:
        out["flags"].append("schedule_changed")
        if abs(ev_sched - rec_sched) > RESCHEDULE_TOLERANCE:
            return {**out, "ok": False, "reason": "game_rescheduled"}
    if first is None:
        out["flags"].append("fallback_scheduled")
    actual = pp.actual_tipoff(snaps.iso(min(rec_sched, ev_sched)), snaps.iso(first) if first else None)
    out["actual_tipoff_utc"] = snaps.iso(actual)
    if first is not None and first < rec_sched:
        out["flags"].append("early_start")
    created = snaps.parse_time(rec["record_created_at_utc"])
    if created >= actual:
        return {**out, "ok": False, "reason": "created_after_actual_tipoff"}
    v = pi.timing_violations(rec["timing"], rec["record_created_at_utc"], actual)
    if v:
        return {**out, "ok": False, "reason": "timing_violation_at_actual_tipoff", "detail": v}
    return {**out, "ok": True, "reason": None}


# --------------------------------------------------------------------------- Stream B: integrity observations
#
# observations() decides WHICH (game, athlete, window) keys are admissible and why the others are not. It
# reads records and outcomes (it must, to check seals, timing, tip-off and participation) but its output
# carries no model value and no outcome statistic: only keys, hashes, provenance, tip-off, label presence,
# participation label and eligibility. accuracy_rows() (Stream A) is the only place values are attached.

#: The exact fields of an integrity observation. A test asserts nothing else ever appears.
OBSERVATION_FIELDS = ("game_id", "athlete_id", "window", "record_sha256", "outcome_sha256", "release_tag",
                      "warehouse_provenance_sha256", "protocol_sha256", "actual_tipoff_utc", "tipoff_flags",
                      "participation", "eligibility", "subgroup_labels", "pairing", "home", "season_type", "injury")

#: Per-endpoint pairing states. Only `unpaired` and `contradictory` are failures; `shared_abstention` is
#: the two pipelines legitimately declining the SAME endpoint on the same gate, which is not a mismatch.
PAIRING_OK = ("paired", "shared_abstention")
PAIRING_FAIL = ("unpaired_lightgbm_only", "unpaired_step8b_only", "missing_prediction", "contradictory_flag",
                # the unconditional (availability-adjusted) value the protocol's primary endpoints are
                # scored on: present for one pipeline only, or for neither although both owed one.
                "unpaired_unconditional_lightgbm_only", "unpaired_unconditional_step8b_only",
                "missing_unconditional")


def _present(pred: Mapping[str, Any], block: str, name: Optional[str]) -> bool:
    """Presence of one endpoint value: is it there and finite? The value itself is never returned."""
    v = pred.get("participation_probability") if name is None else ((pred.get(block) or {}).get(name))
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def endpoint_pairing(player: Mapping[str, Any]) -> Dict[str, Any]:
    """Stream B: do LightGBM and the frozen 8B baseline agree, endpoint by endpoint, for this observation?

    Presence only -- no value is read out, compared or scored. Two layers, because the protocol's
    primary endpoints are scored on the UNCONDITIONAL value while `paired_eligible` describes the
    conditional one:

      1. conditional_on_playing (and participation_probability), which the record's own sealed
         `paired_eligible` flag is re-derived from. A disagreement is `contradictory_flag`: the seal
         is intact, so the flag was wrong when it was written.
      2. availability_adjusted, which inference writes exactly when participation AND a conditional
         value exist. Where both pipelines owe one, both must have it; one-sided or absent is a
         failure. Where participation is a shared abstention nothing is owed, so nothing is required.
    """
    lg = player.get("predictions") or {}
    b8 = (player.get("baseline_8b") or {}).get("predictions") or {}
    lg_why = bool(player.get("abstention_reasons"))
    b8_why = bool((player.get("baseline_8b") or {}).get("abstention_reasons"))
    stored = player.get("paired_eligible")
    part_paired = _present(lg, "conditional_on_playing", None) and _present(b8, "conditional_on_playing", None)
    out: Dict[str, Any] = {}
    for ep in pi.PAIRED_ENDPOINTS:
        a = _present(lg, "conditional_on_playing", None if ep == "participation" else pi.LGBM_NAMES[ep])
        b = _present(b8, "conditional_on_playing", None if ep == "participation" else pi.BASELINE_NAMES[ep])
        if a and b:
            state = "paired"
        elif a:
            state = "unpaired_lightgbm_only"
        elif b:
            state = "unpaired_step8b_only"
        else:                       # neither pipeline predicted it: legitimate only if BOTH said why
            state = "shared_abstention" if (lg_why and b8_why) else "missing_prediction"
        if not isinstance(stored, dict) or stored.get(ep) is not (a and b):
            state = "contradictory_flag"
        elif state == "paired" and ep != "participation" and part_paired:
            ua = _present(lg, "availability_adjusted", LGBM_UNCOND[ep])
            ub = _present(b8, "availability_adjusted", B8_UNCOND[ep])
            if not (ua and ub):
                state = ("unpaired_unconditional_lightgbm_only" if ua else
                         "unpaired_unconditional_step8b_only" if ub else "missing_unconditional")
        out[ep] = state
    return out


#: The exact fields of a pre-outcome pairing item (every player of every sealed record in the window).
PAIRING_ITEM_FIELDS = ("game_id", "athlete_id", "window", "record_sha256", "player_status", "pairing")


def prediction_pairing(records, games, window: str) -> List[Dict[str, Any]]:
    """Stream B, outcome-independent: pair every player of every sealed record in `window`.

    The records handed in have already passed `record_checks` and `timing_errors`, so each is a
    verified, correctly sealed v5 record. Pairing is a property of the record alone -- both pipelines
    ran at the same cutoff on the same assembled item -- so it is checkable the moment the record
    exists, long before tip-off. No outcome is read here, and nothing here says a game was captured,
    played or scored: the eligible-games ledger stays the only capture denominator.
    """
    out = []
    for (gid, w), rec in sorted(records.items()):
        if w != window or gid not in games:
            continue
        for p in rec["players"]:
            out.append({"game_id": gid, "athlete_id": str(p["athlete_id"]), "window": w,
                        "record_sha256": rec["record_sha256"], "player_status": p.get("status"),
                        "pairing": endpoint_pairing(p)})
    return out


def observations(records, outcomes, games, window: str) -> Dict[str, Any]:
    """Stream B for one window: admissible observation keys, excluded keys with reasons, tip-off checks.

    The population rules are exactly the former `rows()` rules, in the same order; never both windows.
    """
    admissible, excluded, why, tipoffs = [], [], defaultdict(int), []
    for (gid, w), rec in sorted(records.items()):
        if w != window or gid not in games:
            continue
        o = outcomes.get(gid)
        reason = None
        if o is None:
            reason = "outcome_pending"
        elif rec["record_sha256"] not in o["prediction_record_sha256"]:
            reason = "outcome_does_not_reference_record"
        else:
            tc = tipoff_check(rec, o)
            tipoffs.append(tc)
            if not tc["ok"]:
                reason = tc["reason"]
        if reason is not None:
            why[reason] += len(rec["players"])
            excluded += [{"game_id": gid, "athlete_id": str(p["athlete_id"]), "window": w, "reason": reason}
                         for p in rec["players"]]
            continue
        wr_ = rec.get("warehouse_release") or {}
        for p in rec["players"]:
            aid = str(p["athlete_id"])
            ol = o["players"].get(aid)
            label = ol["label"] if ol else "unknown"
            ok, reason = pp.candidate_eligible(p, rec, [], label)
            if not ok:
                why[reason] += 1
                excluded.append({"game_id": gid, "athlete_id": aid, "window": w, "reason": reason})
                continue
            admissible.append({
                "game_id": gid, "athlete_id": aid, "window": w,
                "record_sha256": rec["record_sha256"], "outcome_sha256": o.get("outcome_sha256"),
                "release_tag": (wr_.get("base") or {}).get("release_tag"),
                "warehouse_provenance_sha256": wr_.get("provenance_sha256"),
                "protocol_sha256": (rec.get("interval_calibration") or {}).get("prospective_protocol_sha256"),
                "actual_tipoff_utc": tc["actual_tipoff_utc"], "tipoff_flags": list(tc["flags"]),
                "participation": label, "eligibility": reason,
                "subgroup_labels": label_presence(p), "pairing": endpoint_pairing(p),
                "home": p["team_id"] == rec["game"]["home_team_id"],
                "season_type": ELIGIBLE_SEASON_TYPES.get(int(rec["game"].get("season_type") or 0), "other"),
                "injury": injury_level((p.get("source_status") or {}).get("espn_injury_status"))})
    return {"window": window, "admissible": admissible, "excluded": excluded, "exclusions": dict(why),
            "tipoffs": tipoffs}


def observation_key(o: Mapping[str, Any]) -> Tuple[str, str, str]:
    return (o["game_id"], o["athlete_id"], o["window"])


# --------------------------------------------------------------------------- Stream A: accuracy observations


def accuracy_rows(admissible: Sequence[Mapping[str, Any]], records, outcomes) -> List[Dict[str, Any]]:
    """Stream A only: attach frozen model / 8B values and the finalized outcome to Stream B's admissible keys.

    Nothing outside `admissible` can enter. Each key is re-bound to the exact record and outcome Stream B
    saw (by SHA-256); a mismatch is an integrity failure, never a silent re-selection.
    """
    out = []
    for ob in admissible:
        rec = records.get((ob["game_id"], ob["window"]))
        o = outcomes.get(ob["game_id"])
        if rec is None or o is None or rec["record_sha256"] != ob["record_sha256"] \
                or o.get("outcome_sha256") != ob["outcome_sha256"]:
            raise Refused("integrity_failure", f"observation {'/'.join(observation_key(ob))} no longer matches "
                          "the record or outcome Stream B admitted", code=EXIT_INTEGRITY)
        matches = [p for p in rec["players"] if str(p["athlete_id"]) == ob["athlete_id"]]
        if len(matches) != 1:
            raise Refused("integrity_failure", f"observation {'/'.join(observation_key(ob))} matches "
                          f"{len(matches)} player entries", code=EXIT_INTEGRITY)
        player = matches[0]
        out.append({"game_id": ob["game_id"], "athlete_id": ob["athlete_id"], "window": ob["window"],
                    "player": player, "outcome": o["players"][ob["athlete_id"]],
                    "home": ob["home"], "season_type": ob["season_type"], "injury": ob["injury"]})
    return out


def rows(records, outcomes, games, window: str) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Stream B then Stream A for one window (the former single-step `rows()`; same rows, same order)."""
    ob = observations(records, outcomes, games, window)
    return accuracy_rows(ob["admissible"], records, outcomes), ob["exclusions"]


def ledger_games(ledger_dir: Path, freeze: datetime, as_of: datetime) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """The denominator from the independent ledger (task 5A), plus its completeness diagnostics."""
    from backend.scripts import research_eligible_games as eg
    try:
        ex = eg.load_export(ledger_dir, freeze, as_of)
    except eg.LedgerCorrupt as exc:
        raise Refused("integrity_failure", f"eligible-games ledger: {exc}", code=EXIT_INTEGRITY)
    games = {str(g["game_id"]): {**g, "tip": snaps.parse_time(g["scheduled_tipoff_utc"])} for g in ex["eligible_games"]
             if int(g.get("season_type", 0)) in ELIGIBLE_SEASON_TYPES and freeze < snaps.parse_time(g["scheduled_tipoff_utc"]) <= as_of}
    diag = {k: ex[k] for k in ("complete", "excluded", "unresolved", "dates_without_settled_read", "dates_not_yet_settled",
                               "ledger_lines", "ledger_head_sha256")}
    diag["schedule_corrections"] = {g: len(h) for g, h in ex["schedule_corrections"].items()}
    return games, diag


def operational(store, eligible_path, freeze, as_of, protocol, protocol_sha, *, ledger=None) -> Dict[str, Any]:
    """Counts only. No prediction is compared with an outcome here."""
    recs = load_records(store, protocol, protocol_sha)
    outs = load_outcomes(store, as_of)
    ledger_diag = None
    if ledger is not None:
        games, ledger_diag = ledger_games(ledger, freeze, as_of)
    else:
        games = eligible_games(eligible_path, freeze, as_of)
    captured = sum((g, pp.PRIMARY_WINDOW) in recs["records"] for g in games)
    obs = observations(recs["records"], outs["outcomes"], games, pp.PRIMARY_WINDOW)     # Stream B only
    primary, why, tipoffs = obs["admissible"], obs["exclusions"], obs["tipoffs"]
    tip_summary = {"checked": len(tipoffs), "ok": sum(t["ok"] for t in tipoffs),
                   "excluded": {r: sorted(t["game_id"] for t in tipoffs if t["reason"] == r)
                                for r in sorted({t["reason"] for t in tipoffs if not t["ok"]})},
                   "flags": {f: sorted(t["game_id"] for t in tipoffs if f in t["flags"])
                             for f in ("schedule_changed", "early_start", "fallback_scheduled")}}
    first = min((g["tip"] for g in games.values()), default=None)
    days = (as_of.date() - freeze.date()).days
    rep = recs["report"]
    day = {"eligible_game_windows": len(games), "captured_game_windows": captured,
           "timing_violations": len(rep["timing_violations"]), "hash_mismatches": len(rep["hash_mismatches"])}
    alerts = pp.monitor(day)
    for reason, gids in tip_summary["excluded"].items():
        alerts.append(f"actual_tipoff:{reason}:{len(gids)} game(s)")
    if ledger_diag is not None and not ledger_diag["complete"]:
        alerts.append("eligible_games_ledger_incomplete: denominator not final")
    # every eligible game is in the denominator; the ones without a primary record are listed
    missed = sorted(g for g in games if (g, pp.PRIMARY_WINDOW) not in recs["records"])
    pairing_items = prediction_pairing(recs["records"], games, pp.PRIMARY_WINDOW)   # no outcome needed
    integrity = integrity_summary(obs, recs["records"], outs["outcomes"], games, missed, pairing_items)
    if integrity["subgroup_labels"]["observations_missing"]:
        alerts.append(f"subgroup_labels_missing:{integrity['subgroup_labels']['observations_missing']} observation(s)")
    if integrity["subgroup_labels"]["observations_invalid"]:
        alerts.append(f"subgroup_labels_invalid:{integrity['subgroup_labels']['observations_invalid']} observation(s)")
    for scope in ("paired_population", "paired_population_scored"):
        pairing = integrity[scope]
        for reason, n in pairing["failures_by_reason"].items():
            alerts.append(f"{pairing['scope']}:{reason}:{n} endpoint observation(s) "
                          f"[{', '.join(pairing['failed_endpoints'])}]")
    if integrity["paired_population_disposition"]["unresolved"]:
        alerts.append(f"pairing_defect_unresolved:{integrity['paired_population_disposition']['unresolved']} "
                      "record(s) with a pending outcome")
    if integrity["subgroup_labels"]["observations_invalid"]:
        alerts.append("subgroup_labels_outside_closed_category: these subgroups cannot be evaluated")
    return {"version": VERSION, "protocol_sha256": protocol_sha, "as_of_utc": snaps.iso(as_of),
            "freeze_utc": snaps.iso(freeze), "days_observed": days, "scored_primary_rows": len(primary),
            "eligible_games": len(games), "captured_primary_windows": captured,
            "capture_rate": captured / len(games) if games else None,
            "first_eligible_tipoff_utc": snaps.iso(first) if first else None,
            "sample_met": pp.sample_met(days, len(primary)), "analysis_due": pp.analysis_due(days, len(primary)),
            "hard_stop_reached": days >= pp.MAX_OBSERVATION_DAYS,
            "records": rep, "outcomes": {"games": len(outs["outcomes"]), "corrections": outs["corrections"],
                                         "invalid": outs["invalid"]},
            "exclusions": why, "alerts": alerts, "actual_tipoff": tip_summary, "missed_primary_windows": missed,
            "eligible_games_source": "ledger" if ledger is not None else "file", "ledger": ledger_diag,
            "integrity": integrity,
            # loaded files + Stream B's admissible keys, handed to `analyze` only; `status` drops this
            "_internal": {"records": recs["records"], "outcomes": outs["outcomes"], "games": games,
                          "observations": {pp.PRIMARY_WINDOW: obs}}}


#: At most this many keys are listed per endpoint-failure reason (the counts are always complete).
PAIRING_KEYS_LISTED = 50


def pairing_summary(items: Sequence[Mapping[str, Any]], window: str, *, scope: str) -> Dict[str, Any]:
    """Per-endpoint pairing diagnostics over one population: counts, affected keys and reasons.

    `scope` names the population: "prediction_records" (every sealed record in the window, checkable
    before any game finishes) or "scored_observations" (the subset admissible for statistical
    scoring). A pairing result is never evidence of an outcome, a scored row or a captured window.
    """
    endpoints, failures, keys = {}, defaultdict(int), defaultdict(list)
    for ep in pi.PAIRED_ENDPOINTS:
        counts = defaultdict(int)
        for o in items:
            state = o["pairing"][ep]
            counts[state] += 1
            if state in PAIRING_FAIL:
                failures[state] += 1
                keys[f"{ep}:{state}"].append("/".join(observation_key(o)))
        endpoints[ep] = {"assessed": len(items), "paired": counts["paired"],
                         "shared_abstention": counts["shared_abstention"],
                         "failures": {k: counts[k] for k in PAIRING_FAIL if counts[k]},
                         "ok": not any(counts[k] for k in PAIRING_FAIL)}
    return {"scope": scope, "window": window, "assessed": len(items),
            "endpoints": endpoints, "failures_by_reason": dict(sorted(failures.items())),
            "affected_keys": {k: sorted(v)[:PAIRING_KEYS_LISTED] for k, v in sorted(keys.items())},
            "affected_keys_truncated": sorted(k for k, v in keys.items() if len(v) > PAIRING_KEYS_LISTED),
            "ok": not failures,
            "failed_endpoints": sorted(ep for ep, e in endpoints.items() if not e["ok"])}


#: Exclusion reasons that remove a key from scoring for good: it can never re-enter the scored
#: population, so a pairing defect on it is a legitimate exclusion rather than an open question.
#: `outcome_pending` is deliberately absent -- that key may still be scored later.
TERMINAL_EXCLUSIONS = ("outcome_unknown", "abstained", "not_verified_roster", "not_authentic_pregame",
                       "timing_violation", "outcome_does_not_reference_record", "game_rescheduled",
                       "created_after_actual_tipoff", "timing_violation_at_actual_tipoff",
                       "actual_tipoff_evidence_missing", "actual_tipoff_evidence_invalid",
                       "actual_tipoff_contradictory")


def pairing_disposition(pairing_items: Sequence[Mapping[str, Any]], obs: Mapping[str, Any]) -> Dict[str, Any]:
    """Where did each prediction-record pairing failure end up? (Requirement: it must not vanish.)

    A defect found on a sealed record before its outcome exists has exactly three fates:
      * `in_scored_population` -- the key is admissible, so the scored-population gate sees it;
      * `legitimately_excluded` -- the key is out of scoring for good (see TERMINAL_EXCLUSIONS), so
        the defect cannot affect any statistic;
      * `unresolved` -- the outcome is still pending, so the defect is neither gated nor closed.
    Only `unresolved` is an open defect. It is reported, and `guarded_decision` caps the verdict.
    """
    scored = {observation_key(o) for o in obs["admissible"]}
    excluded = {observation_key(o): o["reason"] for o in obs["excluded"]}
    out = {"in_scored_population": [], "legitimately_excluded": [], "unresolved": []}
    reasons: Dict[str, List[str]] = defaultdict(list)
    for it in pairing_items:
        bad = sorted(ep for ep, st in it["pairing"].items() if st in PAIRING_FAIL)
        if not bad:
            continue
        key = observation_key(it)
        name = "/".join(key)
        why = excluded.get(key)
        if key in scored:
            out["in_scored_population"].append(name)
        elif why is not None and why in TERMINAL_EXCLUSIONS:
            out["legitimately_excluded"].append(name)
            reasons[why].append(name)
        else:
            out["unresolved"].append(name)
            reasons[why or "no_record_of_this_key"].append(name)
    return {"window": obs["window"],
            "counts": {k: len(v) for k, v in out.items()},
            "keys": {k: sorted(v)[:PAIRING_KEYS_LISTED] for k, v in out.items()},
            "keys_truncated": sorted(k for k, v in out.items() if len(v) > PAIRING_KEYS_LISTED),
            "by_exclusion_reason": {k: len(v) for k, v in sorted(reasons.items())},
            "unresolved": len(out["unresolved"]),
            "ok": not out["unresolved"]}


def integrity_summary(obs, records, outcomes, games, missed, pairing_items) -> Dict[str, Any]:
    """Stream B counts for `status`: predictions, labels, outcomes. No value is compared with anything."""
    adm = obs["admissible"]
    per_key, per_invalid = defaultdict(int), defaultdict(int)
    invalid_keys = []
    for o in adm:
        for k in o["subgroup_labels"]["missing"]:
            per_key[k] += 1
        for k in o["subgroup_labels"]["invalid"]:
            per_invalid[k] += 1
        if o["subgroup_labels"]["invalid"]:
            invalid_keys.append("/".join(observation_key(o)))
    captured = [g for g in games if (g, obs["window"]) in records]
    return {
        "window": obs["window"],
        "observations_admissible": len(adm),
        "observations_excluded": len(obs["excluded"]),
        "missing_predictions": {"missed_windows": len(missed),
                                "abstained_players": obs["exclusions"].get("abstained", 0),
                                "not_verified_roster": obs["exclusions"].get("not_verified_roster", 0)},
        "subgroup_labels": {"observations_present": sum(o["subgroup_labels"]["status"] == "present" for o in adm),
                            "observations_missing": sum(o["subgroup_labels"]["status"] == "missing" for o in adm),
                            "observations_invalid": sum(o["subgroup_labels"]["status"] == "invalid" for o in adm),
                            "missing_by_label": dict(sorted(per_key.items())),
                            "invalid_by_label": dict(sorted(per_invalid.items())),
                            "invalid_keys": sorted(invalid_keys)[:PAIRING_KEYS_LISTED],
                            "invalid_keys_truncated": len(invalid_keys) > PAIRING_KEYS_LISTED},
        "outcome_availability": {"captured_games": len(captured),
                                 "with_outcome": sum(g in outcomes for g in captured),
                                 "pending": sorted(g for g in captured if g not in outcomes),
                                 "not_referencing_record": sorted(
                                     g for g in captured if g in outcomes and records[(g, obs["window"])]["record_sha256"]
                                     not in outcomes[g]["prediction_record_sha256"])},
        "actual_tipoff_timing_exclusions": sum(1 for t in obs["tipoffs"] if t["reason"] in
                                               ("created_after_actual_tipoff", "timing_violation_at_actual_tipoff")),
        # four populations, kept apart on purpose: what can be paired NOW, what can eventually be
        # scored, what is still waiting for an outcome, and what is excluded or invalid.
        "populations": {"prediction_records_available": len(pairing_items),
                        "observations_admissible": len(adm),
                        "outcome_pending": obs["exclusions"].get("outcome_pending", 0),
                        "excluded_or_invalid": len(obs["excluded"]) - obs["exclusions"].get("outcome_pending", 0)},
        # pairing before any outcome exists: the continuous check
        "paired_population": pairing_summary(pairing_items, obs["window"], scope="prediction_records"),
        # the same rules over the subset Stream A may eventually score (the `analyze` gate reads this)
        "paired_population_scored": pairing_summary(adm, obs["window"], scope="scored_observations"),
        # where every record-scope failure ended up, so none can quietly disappear
        "paired_population_disposition": pairing_disposition(pairing_items, obs),
    }


# --------------------------------------------------------------------------- metrics (analysis only)


def _auc(y: np.ndarray, p: np.ndarray) -> Optional[float]:
    pos, neg = y.sum(), len(y) - y.sum()
    if not pos or not neg:
        return None
    order = np.argsort(p, kind="stable")
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    for v in np.unique(p):                                # average ranks for ties
        m = p == v
        ranks[m] = ranks[m].mean()
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def _pair(rows_, get_a, get_b, endpoint):
    a = {(r["game_id"], r["athlete_id"], r["window"]): get_a(r) for r in rows_}
    b = {(r["game_id"], r["athlete_id"], r["window"]): get_b(r) for r in rows_}
    keys = pp.paired_keys(a, b)          # raises PopulationMismatch: the endpoint is not scored
    return keys, a, b


def _f(x):
    return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None


def metrics(rows_: List[Dict[str, Any]]) -> Dict[str, Any]:
    lg = lambda r: r["player"].get("predictions") or {}
    b8 = lambda r: (r["player"].get("baseline_8b") or {}).get("predictions") or {}
    y_play = {(r["game_id"], r["athlete_id"], r["window"]): 1.0 if r["outcome"]["label"] == "played" else 0.0 for r in rows_}
    out: Dict[str, Any] = {"paired_population_failures": []}

    # participation
    try:
        keys, a, b = _pair(rows_, lambda r: _f(lg(r).get("participation_probability")),
                           lambda r: _f(b8(r).get("participation_probability")), "participation")
        y = np.array([y_play[k] for k in keys]); pa = np.array([a[k] for k in keys]); pb_ = np.array([b[k] for k in keys])
        games = [k[0] for k in keys]
        out["participation"] = {
            "n": len(keys),
            "lightgbm": {"log_loss": float(pp.log_loss(y, pa).mean()), "brier": float(((pa - y) ** 2).mean()),
                         "ece": pp.ece(y, pa), "auc": _auc(y, pa)},
            "step8b": {"log_loss": float(pp.log_loss(y, pb_).mean()), "brier": float(((pb_ - y) ** 2).mean()),
                       "ece": pp.ece(y, pb_), "auc": _auc(y, pb_)},
            "log_loss_difference": pp.paired_bootstrap(games, pp.log_loss(y, pa), pp.log_loss(y, pb_)),
        } if keys else {"n": 0}
    except pp.PopulationMismatch as exc:
        out["paired_population_failures"].append(f"participation: {exc}")

    # unconditional (P(play) x conditional; a DNP scores 0; a missing statistic is excluded, never 0)
    out["unconditional"] = {}
    for st in pp.STATS:
        def obs(r, st=st):
            if r["outcome"]["label"] == "dnp":
                return 0.0
            return _f(r["outcome"].get(st))
        usable = [r for r in rows_ if obs(r) is not None]
        try:
            keys, a, b = _pair(usable, lambda r: _f((lg(r).get("availability_adjusted") or {}).get(LGBM_UNCOND[st])),
                               lambda r: _f((b8(r).get("availability_adjusted") or {}).get(B8_UNCOND[st])), st)
        except pp.PopulationMismatch as exc:
            out["paired_population_failures"].append(f"{st}: {exc}")
            continue
        if not keys:
            out["unconditional"][st] = {"n": 0}
            continue
        yv = {(r["game_id"], r["athlete_id"], r["window"]): obs(r) for r in usable}
        y = np.array([yv[k] for k in keys]); pa = np.array([a[k] for k in keys]); pb_ = np.array([b[k] for k in keys])
        games = [k[0] for k in keys]
        out["unconditional"][st] = {
            "n": len(keys), "missing_statistic_excluded": len(rows_) - len(usable),
            "lightgbm": {"rmse": float(np.sqrt(((pa - y) ** 2).mean())), "mae": float(np.abs(pa - y).mean()),
                         "bias": float((pa - y).mean()), "decile_gap": pp.decile_gap(y, pa)},
            "step8b": {"rmse": float(np.sqrt(((pb_ - y) ** 2).mean())), "mae": float(np.abs(pb_ - y).mean()),
                       "bias": float((pb_ - y).mean()), "decile_gap": pp.decile_gap(y, pb_)},
            "rmse_difference": pp.paired_bootstrap(games, (pa - y) ** 2, (pb_ - y) ** 2, root=True),
            "mae_difference": pp.paired_bootstrap(games, np.abs(pa - y), np.abs(pb_ - y)),
            "_sq": {"keys": keys, "a": ((pa - y) ** 2).tolist(), "b": ((pb_ - y) ** 2).tolist()},
        }

    # conditional on playing, and frozen intervals (played rows only)
    out["conditional"], out["intervals"] = {}, {}
    played = [r for r in rows_ if r["outcome"]["label"] == "played"]
    for st in pp.STATS:
        pr_ = [r for r in played if _f(r["outcome"].get(st)) is not None]
        try:
            keys, a, b = _pair(pr_, lambda r: _f((lg(r).get("conditional_on_playing") or {}).get(pi.LGBM_NAMES[st])),
                               lambda r: _f((b8(r).get("conditional_on_playing") or {}).get(pi.BASELINE_NAMES[st])), st)
        except pp.PopulationMismatch as exc:
            out["paired_population_failures"].append(f"{st}_conditional: {exc}")
            keys = []
        if keys:
            yv = {(r["game_id"], r["athlete_id"], r["window"]): float(r["outcome"][st]) for r in pr_}
            y = np.array([yv[k] for k in keys]); pa = np.array([a[k] for k in keys]); pb_ = np.array([b[k] for k in keys])
            games = [k[0] for k in keys]
            loss = (lambda p_: np.abs(p_ - y)) if st == "minutes" else (lambda p_: (p_ - y) ** 2)
            name = "mae" if st == "minutes" else "rmse"
            f = (lambda v: float(v.mean())) if st == "minutes" else (lambda v: float(np.sqrt(v.mean())))
            out["conditional"][st] = {"n": len(keys), "primary": name, "lightgbm": f(loss(pa)), "step8b": f(loss(pb_)),
                                      "difference": pp.paired_bootstrap(games, loss(pa), loss(pb_), root=st != "minutes")}
        else:
            out["conditional"][st] = {"n": 0}
        iv = [(r, r["player"]["intervals_conditional"][st]) for r in pr_
              if (r["player"].get("intervals_conditional") or {}).get(st, {}).get("status") == "predicted"]
        levels = {}
        for lvl in pi.INTERVAL_LEVELS:
            if not iv:
                break
            y = np.array([float(r["outcome"][st]) for r, _ in iv])
            lo = np.array([x["levels"][lvl]["lower"] for _, x in iv]); hi = np.array([x["levels"][lvl]["upper"] for _, x in iv])
            alpha = 1 - float(lvl)
            score = (hi - lo) + (2 / alpha) * (lo - y) * (y < lo) + (2 / alpha) * (y - hi) * (y > hi)
            levels[lvl] = {"coverage": float(((y >= lo) & (y <= hi)).mean()), "mean_width": float((hi - lo).mean()),
                           "interval_score": float(score.mean())}
        out["intervals"][st] = {"n": len(iv), "levels": levels}

    # subgroups: unconditional RMSE change (LightGBM vs 8B) in reliable groups
    groups = {"home": lambda r: "home" if r["home"] else "away", "season_type": lambda r: r["season_type"],
              "espn_injury_status": lambda r: r["injury"],
              **{k: (lambda r, k=k: scoring_label(r["player"], k))
                 for k in ("back_to_back", "low_minutes_l10", "dnp_l10", "team_changed_l10")}}
    by_key = {(r["game_id"], r["athlete_id"], r["window"]): r for r in rows_}
    deg: Dict[str, float] = {}
    sizes: Dict[str, int] = {}
    non_evidence: Dict[str, int] = {}
    evaluated: Dict[str, List[str]] = {g: [] for g in groups}
    blocked: Dict[str, List[str]] = defaultdict(list)
    for st, u in out["unconditional"].items():
        if "_sq" not in u:
            continue
        for gname, fn in groups.items():
            levels = defaultdict(int)
            for k in u["_sq"]["keys"]:
                levels[fn(by_key[k])] += 1
            if levels.get(MISSING_LABEL):
                blocked[gname].append(f"{st}:{levels[MISSING_LABEL]} rows without the label")
            elif levels.get(INVALID_LABEL):
                blocked[gname].append(f"{st}:{levels[INVALID_LABEL]} rows with a label outside its category")
            elif not any(n >= pp.RELIABLE_N for lv, n in levels.items()
                         if lv not in (INDETERMINATE, MISSING_LABEL, INVALID_LABEL)):
                blocked[gname].append(f"{st}:no level reaches n={pp.RELIABLE_N}")
            else:
                evaluated[gname].append(st)
            buckets = defaultdict(list)
            for k, sa, sb in zip(u["_sq"]["keys"], u["_sq"]["a"], u["_sq"]["b"]):
                buckets[fn(by_key[k])].append((sa, sb))
            for level, vals in buckets.items():
                sizes[f"{st}|{gname}={level}"] = len(vals)
                if level in NON_EVIDENCE_LEVELS:
                    # absent or malformed metadata is not a subgroup of players: its size is kept as
                    # evidence (and blocks the subgroup above), but it never forms a statistical level
                    # and never contributes a degradation ratio the protocol would read as a subgroup.
                    non_evidence[f"{st}|{gname}={level}"] = len(vals)
                    continue
                if len(vals) >= pp.RELIABLE_N:
                    ra = math.sqrt(sum(v[0] for v in vals) / len(vals)); rb = math.sqrt(sum(v[1] for v in vals) / len(vals))
                    deg[f"{st}|{gname}={level}"] = ra / rb - 1 if rb > 0 else float("inf")
        del u["_sq"]
    out["subgroups"] = {"reliable_degradation": deg, "sizes": sizes, "read_from_record_labels": list(LABEL_SUBGROUPS),
                        "non_evidence_levels": non_evidence,
                        "excluded_from_degradation": list(NON_EVIDENCE_LEVELS),
                        "rows_with_invalid_label": {g: sum(1 for r in rows_ if scoring_label(r["player"], g) == INVALID_LABEL)
                                                    for g in LABEL_LEVELS},
                        "evaluated": {g: sorted(v) for g, v in evaluated.items()},
                        "not_evaluated_because": dict(blocked),
                        "unmapped_injury_levels": sorted({k.split("=", 1)[1] for k in sizes
                                                          if "|espn_injury_status=unmapped:" in k})}
    return out


def subgroup_completeness(protocol: Dict[str, Any], m: Dict[str, Any]) -> Dict[str, Any]:
    """Which protocol subgroups were evaluated on the primary window for every unconditional stat."""
    evaluated = (m.get("subgroups") or {}).get("evaluated") or {}
    out = {"required": list(protocol["subgroups"]["groups"]), "evaluated": [], "missing": [], "diagnostic_only": []}
    for name in out["required"]:
        key = PROTOCOL_SUBGROUPS.get(name)
        if key == WINDOW_DIAGNOSTIC:
            out["diagnostic_only"].append(name)        # protocol windows: T-30 is reported, never decided
        elif key is not None and sorted(evaluated.get(key) or []) == sorted(pp.STATS):
            out["evaluated"].append(name)
        else:
            out["missing"].append(name)
    out["why_missing"] = {name: ((m.get("subgroups") or {}).get("not_evaluated_because") or {}).get(
        PROTOCOL_SUBGROUPS.get(name), ["no evaluation"]) for name in out["missing"]}
    return out


def guarded_decision(base: Dict[str, Any], completeness: Dict[str, Any],
                     disposition: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """`prospective_protocol.decide()` unchanged, then: missing evidence can never yield GO.

    Two guards, both using the protocol's own residual rule that anything neither NO_GO nor GO is
    INCONCLUSIVE, so neither changes `decide()` or the protocol text:
      * a required subgroup that was not evaluated (task 1);
      * an unresolved prediction-record pairing defect: a sealed record whose LightGBM/8B pairing
        failed and whose outcome is still pending, so the scored-population gate never saw it.
    NO_GO stays NO_GO; GO becomes INCONCLUSIVE; INCONCLUSIVE gains the reasons. HALT never reaches
    here (analyze refuses first).
    """
    missing = [f"subgroup '{g}' not evaluated" for g in completeness["missing"]]
    if disposition and disposition["unresolved"]:
        missing.append(f"{disposition['unresolved']} prediction record(s) with an unresolved pairing "
                       "defect and a pending outcome")
    out = {**base, "protocol_decide_verdict": base["verdict"], "subgroup_completeness": completeness,
           "pairing_disposition": dict(disposition) if disposition else None}
    if base["verdict"] == "GO" and missing:
        out.update(verdict="INCONCLUSIVE", reasons=missing)
    elif base["verdict"] == "INCONCLUSIVE":
        out["reasons"] = list(base["reasons"]) + missing
    return out


def evaluate(op: Dict[str, Any], m: Dict[str, Any], protocol: Dict[str, Any]) -> Dict[str, Any]:
    first = op["first_eligible_tipoff_utc"]
    gates = {
        "protocol_hash_recorded_before_first_scored_game": first is None or snaps.parse_time(op["freeze_utc"]) < snaps.parse_time(first),
        "frozen_hashes_in_every_record": not op["records"]["hash_mismatches"],
        "capture_rate_at_least_0.95": op["capture_rate"] is not None and op["capture_rate"] >= pp.CAPTURE_RATE_MIN,
        "no_timing_violation": not op["records"]["timing_violations"],
        # Stream A: the two pipelines' scored key sets were identical for every endpoint it scored
        "paired_populations_identical": not m["paired_population_failures"],
        # Stream B, independently, on the population Stream A may score: every admissible observation
        # pairs (or shares an abstention) per endpoint. It is checked from the records alone, so an
        # endpoint Stream A never reached cannot hide a mismatch. Records whose game has no outcome
        # are not in this population and never gate the decision; they are watched continuously instead.
        "paired_populations_identical_stream_b": op["integrity"]["paired_population_scored"]["ok"],
    }
    unc = m["unconditional"]
    e = pp.Evaluation(
        gates=gates, sample_met=op["sample_met"],
        participation_log_loss=(m.get("participation") or {}).get("log_loss_difference", {}).get("state", "not_shown"),
        unconditional_rmse={st: (unc.get(st) or {}).get("rmse_difference", {}).get("state", "not_shown") for st in pp.STATS},
        participation_ece=(m.get("participation") or {}).get("lightgbm", {}).get("ece", float("inf")),
        decile_gaps={st: (unc.get(st) or {}).get("lightgbm", {}).get("decile_gap", float("inf")) for st in pp.STATS},
        subgroup_degradation=m["subgroups"]["reliable_degradation"],
        coverage_80={st: ((m["intervals"].get(st) or {}).get("levels") or {}).get("0.8", {}).get("coverage", float("nan"))
                     for st in pp.STATS},
    )
    # a missing 80% coverage can never pass the tolerance check
    e.coverage_80 = {k: (v if v == v else -1.0) for k, v in e.coverage_80.items()}
    return {"gates": gates, **guarded_decision(pp.decide(e), subgroup_completeness(protocol, m),
                                               op["integrity"]["paired_population_disposition"])}


# --------------------------------------------------------------------------- sealed integrity manifest (Stream B)
#
# The manifest is Stream B's evidence, serialized canonically and sealed with SHA-256. It is assembled
# ONLY from the functions above -- there is no second set of checks and no second scoring path -- and it
# holds no model value, no outcome statistic and no performance figure of any kind.
#
# Each manifest names the exact input snapshot it was built from (`input_inventory`), so a later cycle
# with new outcomes produces a DIFFERENT manifest rather than contradicting an earlier one. Manifests are
# written once per `as_of`, read-only, and never rewritten.

MANIFEST_SCHEMA = "integrity-manifest-1"
MANIFEST_DIR = "status"
#: Every exclusion reason `observations()` can record. A reason outside this vocabulary is an inventory
#: defect, so a new reason can never pass unnoticed into the sealed evidence.
EXCLUSION_REASONS = ("outcome_pending", "outcome_does_not_reference_record", "outcome_unknown",
                     "not_authentic_pregame", "timing_violation", "not_verified_roster", "abstained",
                     "actual_tipoff_evidence_missing", "actual_tipoff_evidence_invalid",
                     "actual_tipoff_contradictory", "game_rescheduled", "created_after_actual_tipoff",
                     "timing_violation_at_actual_tipoff")


def manifest_vocabulary() -> Dict[str, Any]:
    """The validation vocabulary, taken from the live definitions rather than copied."""
    return {"pairing_states_ok": list(PAIRING_OK), "pairing_states_failed": list(PAIRING_FAIL),
            "non_evidence_levels": list(NON_EVIDENCE_LEVELS), "terminal_exclusions": sorted(TERMINAL_EXCLUSIONS),
            "exclusion_reasons": sorted(EXCLUSION_REASONS), "label_levels": {k: list(v) for k, v in LABEL_LEVELS.items()},
            "label_subgroups": list(LABEL_SUBGROUPS), "paired_endpoints": list(pi.PAIRED_ENDPOINTS),
            "scored_outcome_labels": list(SCORED_LABELS), "windows": {"primary": pp.PRIMARY_WINDOW,
                                                                      "diagnostic": "T-30"}}


def window_evidence(records, outcomes, games, window: str) -> Dict[str, Any]:
    """All of Stream B's evidence for ONE window, reusing the same functions `status` runs."""
    obs = observations(records, outcomes, games, window)
    items = prediction_pairing(records, games, window)
    missed = sorted(g for g in games if (g, window) not in records)
    return {
        "window": window,
        "integrity": integrity_summary(obs, records, outcomes, games, missed, items),
        "capture": {"eligible_games": len(games),
                    "captured_windows": sum((g, window) in records for g in games),
                    "capture_rate": (sum((g, window) in records for g in games) / len(games)) if games else None,
                    "missed_windows": missed},
        "prediction_records": {gid: {"record_sha256": rec["record_sha256"],
                                     "snapshot_sha256": (rec.get("snapshot") or {}).get("sha256"),
                                     "record_created_at_utc": rec["record_created_at_utc"],
                                     "scheduled_tipoff_utc": rec["game"]["scheduled_tipoff_utc"],
                                     "release_tag": ((rec.get("warehouse_release") or {}).get("base") or {}).get("release_tag"),
                                     "warehouse_provenance_sha256": (rec.get("warehouse_release") or {}).get("provenance_sha256"),
                                     "timing_violations": sorted(rec.get("timing_violations") or [])}
                              for (gid, w), rec in sorted(records.items()) if w == window and gid in games},
        "admissible_keys": sorted("/".join(observation_key(o)) for o in obs["admissible"]),
        "excluded_keys": sorted(["/".join(observation_key(o)) + ":" + o["reason"] for o in obs["excluded"]]),
        "subgroup_label_status": {"/".join(observation_key(o)): o["subgroup_labels"]["status"]
                                  for o in sorted(obs["admissible"], key=observation_key)},
        "endpoint_pairing": {"/".join(observation_key(o)): dict(sorted(o["pairing"].items()))
                             for o in sorted(items, key=observation_key)},
        "actual_tipoff": sorted(({"game_id": t["game_id"], "ok": t["ok"], "reason": t["reason"],
                                  "flags": sorted(t["flags"]), "evidence_status": t.get("evidence_status"),
                                  "actual_tipoff_utc": t.get("actual_tipoff_utc")} for t in obs["tipoffs"]),
                                key=lambda t: t["game_id"]),
    }


def input_inventory(records, outcomes, games, report, outcome_report, ledger_diag) -> Dict[str, Any]:
    """The exact snapshot this manifest was built from, plus the fail-closed checks on it.

    `ok` is false when the inventory is ambiguous or contradictory: a duplicate window, an unreadable
    or unverifiable file, a hash mismatch, an outcome whose game has no record, or an exclusion reason
    outside the sealed vocabulary. `analyze` refuses on a false `ok`; `status` reports it and continues.
    """
    defects = []
    if report["duplicate_windows"]:
        defects.append(f"duplicate_game_windows:{sorted(set(report['duplicate_windows']))}")
    if report["hash_mismatches"]:
        defects.append(f"record_hash_mismatch:{sorted(set(report['hash_mismatches']))}")
    if outcome_report["invalid"]:
        defects.append(f"unverifiable_outcome_file:{sorted(set(outcome_report['invalid']))}")
    orphan = sorted(gid for gid in outcomes if not any(k[0] == gid for k in records))
    if orphan:
        defects.append(f"outcome_without_any_prediction_record:{orphan}")
    # The snapshot identity covers every input seen, the defects among them: a file that was rejected
    # or duplicated still changes what this snapshot is, so it can never be silently absorbed.
    entries = sorted([f"record:{gid}/{w}:{rec['record_sha256']}" for (gid, w), rec in records.items()] +
                     [f"outcome:{gid}:{o['outcome_sha256']}" for gid, o in outcomes.items()] +
                     [f"eligible_game:{gid}:{g['scheduled_tipoff_utc']}" for gid, g in games.items()] +
                     [f"defect:{d}" for d in defects] + [f"files_read:{report['files']}"] +
                     ([f"ledger_state:{pp.hashlib.sha256(pp.canonical(ledger_diag).encode()).hexdigest()}"]
                      if ledger_diag else []))
    return {"entries_sha256": pp.hashlib.sha256(pp.canonical(entries).encode()).hexdigest(),
            "counts": {"prediction_records": len(records), "outcomes": len(outcomes),
                       "eligible_games": len(games), "entries": len(entries)},
            "ledger_head_sha256": (ledger_diag or {}).get("ledger_head_sha256"),
            "outcome_corrections": {gid: c["files"] for gid, c in sorted(outcome_report["corrections"].items())},
            "defects": defects, "ok": not defects}


def build_manifest(op: Mapping[str, Any], protocol: Mapping[str, Any], protocol_sha: str) -> Dict[str, Any]:
    """Assemble and seal the manifest from one `operational()` result (its `_internal` snapshot)."""
    i = op["_internal"]
    recs, outs, games = i["records"], i["outcomes"], i["games"]
    windows = {w: window_evidence(recs, outs, games, w) for w in (pp.PRIMARY_WINDOW, "T-30")}
    inv = input_inventory(recs, outs, games, op["records"], op["outcomes"], op["ledger"])
    releases: Dict[str, set] = defaultdict(set)
    for rec in recs.values():
        wr = rec.get("warehouse_release") or {}
        releases[((wr.get("base") or {}).get("release_tag")) or "unidentified"].add(
            wr.get("provenance_sha256") or "none")
    unknown = sorted({x.split(":")[-1] for ev in windows.values() for x in ev["excluded_keys"]} - set(EXCLUSION_REASONS))
    if unknown:
        inv["defects"].append(f"exclusion_reason_outside_vocabulary:{unknown}")
        inv["ok"] = False
    fi = protocol["frozen_inputs"]
    man = {
        # No clock-derived value belongs in the body: `as_of_utc` and `days_observed` would make two
        # cycles that saw IDENTICAL inputs produce different evidence, and a reused manifest would then
        # misstate the cycle that reused it. Every as-of sensitive input (the outcomes in scope, the
        # eligible games, the ledger state) is folded into `input_inventory`, so the body is exactly
        # the snapshot. The clock lives per cycle in the index and, for the final run, in the pin.
        "schema_version": MANIFEST_SCHEMA, "label": "RESEARCH_ONLY", "scorer_version": VERSION,
        "freeze_utc": op["freeze_utc"],
        "protocol": {"sha256": protocol_sha, "version": protocol.get("version"),
                     "frozen_inputs": {"model_files_sha256": dict(sorted(fi["model_files_sha256"].items())),
                                       "feature_schemas_sha256": dict(sorted(fi["feature_schemas_sha256"].items())),
                                       "interval_source_sha256": fi["interval_source_sha256"],
                                       "interval_method": fi["interval_method"],
                                       "protocol_v2_sha256": fi["protocol_v2_sha256"]},
                     "record_schema_accepted": pi.RECORD_SCHEMA,
                     "record_schemas_admissible": [pi.RECORD_SCHEMA, pi.THRESHOLD_RECORD_SCHEMA]},
        "warehouse_releases": {tag: sorted(shas) for tag, shas in sorted(releases.items())},
        "eligible_games_source": op["eligible_games_source"], "ledger": op["ledger"],
        "outcomes": {gid: {"outcome_sha256": o["outcome_sha256"], "finalized_at_utc": o["finalized_at_utc"],
                           "game_end_utc": o.get("game_end_utc"),
                           "prediction_record_sha256": sorted(o["prediction_record_sha256"]),
                           "correction_versions": op["outcomes"]["corrections"].get(gid, {}).get("files", 1),
                           "corrected_athletes": sorted(op["outcomes"]["corrections"].get(gid, {})
                                                        .get("changed_athletes", []))}
                     for gid, o in sorted(outs.items())},
        "windows": windows, "input_inventory": inv, "vocabulary": manifest_vocabulary(),
        "unresolved_integrity_defects": sorted(
            [f"{w}:pairing_defect_unresolved:{k}" for w, ev in windows.items()
             for k in ev["integrity"]["paired_population_disposition"]["keys"]["unresolved"]] +
            [f"inventory:{d}" for d in inv["defects"]] +
            [f"records:timing_violation:{t['game_window']}" for t in op["records"]["timing_violations"]]),
    }
    man["manifest_sha256"] = manifest_sha256(man)
    return man


def manifest_sha256(man: Mapping[str, Any]) -> str:
    """The seal, over everything except the seal itself."""
    return pp.hashlib.sha256(pp.canonical({k: v for k, v in man.items() if k != "manifest_sha256"}).encode()).hexdigest()


def verify_manifest(man: Mapping[str, Any]) -> bool:
    return man.get("schema_version") == MANIFEST_SCHEMA and man.get("manifest_sha256") == manifest_sha256(man)


def manifest_path(store, inventory_sha256: str) -> Path:
    """One file per input snapshot, named by it. A later cycle's inputs produce a NEW file and can
    never overwrite or contradict an earlier snapshot's evidence; identical inputs reuse this one."""
    return Path(store) / MANIFEST_DIR / f"integrity-{inventory_sha256[:12]}.json"


def manifests_for(store) -> List[Path]:
    return sorted((Path(store) / MANIFEST_DIR).glob("integrity-*.json"))


MANIFEST_INDEX = "manifest-index.jsonl"
FINAL_INVENTORY = "FINAL_INVENTORY.json"


def append_index(store, as_of: datetime, man: Mapping[str, Any], sealed: Mapping[str, Any]) -> None:
    """One append-only line per cycle: which snapshot this cycle saw, and which manifest holds it.

    A quiet cycle (inputs unchanged) writes only this line and reuses the manifest already sealed for
    that snapshot, so repeated collection cannot grow the store by a full manifest each run.
    """
    path = Path(store) / MANIFEST_DIR / MANIFEST_INDEX
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"as_of_utc": snaps.iso(as_of), "inventory_sha256": man["input_inventory"]["entries_sha256"],
            "manifest_sha256": sealed["manifest_sha256"], "manifest": Path(sealed["path"]).name if sealed["path"] else None,
            "sealed_now": bool(sealed["written"]), "reused_snapshot": bool(sealed.get("deduplicated")),
            "inventory_ok": man["input_inventory"]["ok"]}
    with open(path, "a") as f:
        f.write(json.dumps(line, sort_keys=True) + "\n")


def write_manifest(store, man: Mapping[str, Any]) -> Dict[str, Any]:
    """Write once, read-only, one file per input snapshot.

    A cycle whose inputs are unchanged reuses the manifest already sealed for that snapshot and writes
    nothing: the body carries no clock-derived value, so the reused evidence is exactly this cycle's
    evidence. Nothing is deleted, overwritten or chosen arbitrarily. A file that holds DIFFERENT
    evidence for the same inputs is an integrity failure.
    """
    path = manifest_path(store, man["input_inventory"]["entries_sha256"])
    body = json.dumps(man, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if path.exists():
        existing = json.loads(path.read_text())
        if existing.get("manifest_sha256") != man["manifest_sha256"]:
            raise Refused("integrity_failure", f"the sealed manifest {path.name} holds different evidence for "
                          f"the same inputs ({existing.get('manifest_sha256')} != {man['manifest_sha256']})",
                          code=EXIT_INTEGRITY)
        return {"path": str(path), "written": False, "deduplicated": True,
                "manifest_sha256": man["manifest_sha256"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as f:
        f.write(body)
    return {"path": str(path), "written": True, "deduplicated": False,
            "manifest_sha256": man["manifest_sha256"]}


def pin_path(store) -> Path:
    return Path(store) / MANIFEST_DIR / FINAL_INVENTORY


def read_pin(store) -> Optional[Dict[str, Any]]:
    p = pin_path(store)
    return json.loads(p.read_text()) if p.exists() else None


def write_pin(store, as_of: datetime, man: Mapping[str, Any], sealed: Mapping[str, Any]) -> Dict[str, Any]:
    """Pin ONE finalized input inventory, write-once and read-only.

    Collection keeps appending snapshots; this names the single snapshot the one permitted analysis
    will score. It never deletes or alters a manifest, and an existing pin for other inputs is an
    integrity failure rather than a silent re-pin.
    """
    pin = {"schema_version": "final-inventory-1", "as_of_utc": snaps.iso(as_of),
           "inventory_sha256": man["input_inventory"]["entries_sha256"],
           "manifest_sha256": man["manifest_sha256"], "manifest": Path(sealed["path"]).name,
           "protocol_sha256": man["protocol"]["sha256"],
           "scored_window": pp.PRIMARY_WINDOW, "diagnostic_window": "T-30"}
    path = pin_path(store)
    existing = read_pin(store)
    if existing is not None:
        if (existing.get("inventory_sha256"), existing.get("manifest_sha256")) != \
                (pin["inventory_sha256"], pin["manifest_sha256"]):
            raise Refused("integrity_failure", "a different input inventory is already pinned for the final "
                          f"analysis ({existing.get('as_of_utc')} / {existing.get('inventory_sha256')})",
                          code=EXIT_INTEGRITY)
        return {**pin, "pinned_now": False}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(pin, indent=2, sort_keys=True) + "\n")
    return {**pin, "pinned_now": True}


def check_pin(store, man: Mapping[str, Any], as_of: datetime) -> Dict[str, Any]:
    """The pinned snapshot must be exactly the one just rebuilt from the ledger, records and outcomes."""
    pin = read_pin(store)
    if pin is None:
        return {"pinned": False}
    if pin["as_of_utc"] != snaps.iso(as_of):
        raise Refused("integrity_failure", f"the pinned inventory is for as-of {pin['as_of_utc']}, not "
                      f"{snaps.iso(as_of)}", code=EXIT_INTEGRITY)
    if pin["inventory_sha256"] != man["input_inventory"]["entries_sha256"]:
        raise Refused("integrity_failure", "the inputs changed after finalization: inventory "
                      f"{man['input_inventory']['entries_sha256']} != pinned {pin['inventory_sha256']}",
                      code=EXIT_INTEGRITY)
    if pin["manifest_sha256"] != man["manifest_sha256"]:
        raise Refused("integrity_failure", "the pinned manifest does not match the rebuilt evidence: "
                      f"{man['manifest_sha256']} != {pin['manifest_sha256']}", code=EXIT_INTEGRITY)
    if pin.get("protocol_sha256") != man["protocol"]["sha256"]:
        raise Refused("integrity_failure", "the pinned inventory was finalized under another protocol",
                      code=EXIT_INTEGRITY)
    return {"pinned": True, **pin}


# --------------------------------------------------------------------------- commands


def finalize(store, eligible_path, freeze, as_of, protocol_dir: Path = PROTOCOL_DIR, ledger: Optional[Path] = None):
    """Seal this snapshot and pin it as the inventory the one permitted analysis will score.

    Stream B only: it computes no metric. It refuses an unusable inventory, and refuses to re-pin
    different inputs. Collection may continue afterwards; later snapshots are sealed as usual and are
    simply not the pinned one.
    """
    protocol, sha = load_protocol(protocol_dir)
    op = operational(store, eligible_path, freeze, as_of, protocol, sha, ledger=ledger)
    man = build_manifest(op, protocol, sha)
    if not man["input_inventory"]["ok"]:
        raise Refused("integrity_failure", "input inventory not usable: " +
                      "; ".join(man["input_inventory"]["defects"]), code=EXIT_INTEGRITY)
    if op["ledger"] is not None and not op["ledger"]["complete"]:
        raise Refused("ledger_incomplete", "the eligible-games denominator is not final for this as-of date")
    sealed = write_manifest(store, man)
    append_index(store, as_of, man, sealed)
    pin = write_pin(store, as_of, man, sealed)
    return {"status": "ok", "manifest": sealed["path"], "pin": str(pin_path(store)),
            "as_of_utc": snaps.iso(as_of), "inventory_sha256": pin["inventory_sha256"],
            "manifest_sha256": pin["manifest_sha256"], "pinned_now": pin["pinned_now"],
            "unresolved_integrity_defects": man["unresolved_integrity_defects"],
            "scored_observations": len(man["windows"][pp.PRIMARY_WINDOW]["admissible_keys"]),
            "diagnostic_observations": len(man["windows"]["T-30"]["admissible_keys"])}


def analyze(store, eligible_path, freeze, as_of, out_dir: Optional[Path] = None, protocol_dir: Path = PROTOCOL_DIR,
            ledger: Optional[Path] = None):
    protocol, sha = load_protocol(protocol_dir)
    out_dir = Path(out_dir or Path(store) / "analysis")
    if out_dir.exists() and any(out_dir.glob("*.json")):
        raise Refused("analysis_already_run", ", ".join(p.name for p in out_dir.glob("*.json")), code=EXIT_ALREADY)
    op = operational(store, eligible_path, freeze, as_of, protocol, sha, ledger=ledger)
    if op["ledger"] is not None and not op["ledger"]["complete"]:
        raise Refused("ledger_incomplete", "the eligible-games denominator is not final for this as-of date")
    if op["records"]["hash_mismatches"] or op["records"]["timing_violations"]:
        raise Refused("halt", "hash mismatch or timing violation must be reviewed before any analysis",
                      code=EXIT_INTEGRITY)
    if not op["analysis_due"]:
        raise Refused("analysis_not_authorized",
                      f"days {op['days_observed']}/{pp.MIN_OBSERVATION_DAYS}, rows {op['scored_primary_rows']}/"
                      f"{pp.TARGET_OBSERVATIONS}, hard stop {pp.MAX_OBSERVATION_DAYS} days")
    # --- pin this input snapshot and independently rebuild Stream B's evidence -----------------
    man = build_manifest(op, protocol, sha)
    if not man["input_inventory"]["ok"]:
        raise Refused("integrity_failure", "input inventory not usable: " +
                      "; ".join(man["input_inventory"]["defects"]), code=EXIT_INTEGRITY)
    if not verify_manifest(man):
        raise Refused("integrity_failure", "the rebuilt manifest does not verify", code=EXIT_INTEGRITY)
    # ONE input snapshot is scored: the pinned one. `finalize` pins it; if nothing is pinned yet, this
    # authorized run finalizes now. Selection is always by the pinned inventory hash, so other sealed
    # snapshots -- which continuous collection keeps producing -- are never chosen arbitrarily and
    # never block the analysis. check_pin re-derives the snapshot from the live ledger, records and
    # outcomes and refuses any change since finalization.
    pinned = check_pin(store, man, as_of)
    path = manifest_path(store, man["input_inventory"]["entries_sha256"])
    if path.exists():
        sealed = json.loads(path.read_text())
        if not verify_manifest(sealed):
            raise Refused("integrity_failure", f"the sealed manifest {path.name} does not verify", code=EXIT_INTEGRITY)
        if sealed["manifest_sha256"] != man["manifest_sha256"]:
            raise Refused("integrity_failure", f"the sealed manifest {path.name} disagrees with the rebuilt "
                          f"evidence: {sealed['manifest_sha256']} != {man['manifest_sha256']}", code=EXIT_INTEGRITY)
    written = write_manifest(store, man)
    append_index(store, as_of, man, written)
    pin = write_pin(store, as_of, man, written)            # a no-op when `finalize` already pinned this snapshot
    internal = op.pop("_internal")
    recs, outs = internal["records"], internal["outcomes"]
    obs1 = internal["observations"][pp.PRIMARY_WINDOW]
    obs2 = observations(recs, outs, internal["games"], "T-30")
    for ev, obs in ((man["windows"][pp.PRIMARY_WINDOW], obs1), (man["windows"]["T-30"], obs2)):
        if ev["admissible_keys"] != sorted("/".join(observation_key(o)) for o in obs["admissible"]):
            raise Refused("integrity_failure", f"the {ev['window']} population does not match the manifest",
                          code=EXIT_INTEGRITY)
    # Stream A: values are attached only here, and only to the keys the VERIFIED evidence admits
    primary = accuracy_rows(obs1["admissible"], recs, outs)
    secondary, why2 = accuracy_rows(obs2["admissible"], recs, outs), obs2["exclusions"]
    m_primary = metrics(primary)
    result = {"schema_version": "prospective-analysis-1", "label": "RESEARCH_ONLY", "operational": op,
              "integrity_manifest": {"schema_version": man["schema_version"], "sha256": man["manifest_sha256"],
                                     "path": written["path"],   # whether THIS run sealed it is not evidence
                                     "input_inventory_sha256": man["input_inventory"]["entries_sha256"],
                                     "unresolved_integrity_defects": man["unresolved_integrity_defects"],
                                     "scored_observations": len(man["windows"][pp.PRIMARY_WINDOW]["admissible_keys"]),
                                     "diagnostic_observations": len(man["windows"]["T-30"]["admissible_keys"])},
              "primary_window": pp.PRIMARY_WINDOW, "metrics": m_primary, "decision": evaluate(op, m_primary, protocol),
              "secondary_window": {"window": "T-30", "exclusions": why2, "metrics": metrics(secondary),
                                   "note": "reported only; does not enter the decision"}}
    result["analysis_sha256"] = pp.hashlib.sha256(pp.canonical(result).encode()).hexdigest()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"analysis-{as_of:%Y%m%dT%H%M%SZ}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)   # the one analysis; never rewritten
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(result, indent=2, sort_keys=True, default=float) + "\n")
    return {"status": "ok", "analysis": str(path), "verdict": result["decision"]["verdict"],
            "reasons": result["decision"]["reasons"]}


def status(store, eligible_path, freeze, as_of, protocol_dir: Path = PROTOCOL_DIR, ledger: Optional[Path] = None,
           seal: bool = True):
    """Stream B, continuous: counts, integrity evidence and the sealed manifest. No accuracy figure."""
    protocol, sha = load_protocol(protocol_dir)
    op = operational(store, eligible_path, freeze, as_of, protocol, sha, ledger=ledger)
    man = build_manifest(op, protocol, sha)
    op.pop("_internal")
    # continuous collection: reuse the manifest already sealed for this snapshot, record the cycle
    written = write_manifest(store, man) if seal else {
        "path": None, "written": False, "deduplicated": False, "manifest_sha256": man["manifest_sha256"]}
    if seal:
        append_index(store, as_of, man, written)
    halt = bool(op["records"]["hash_mismatches"] or op["records"]["timing_violations"])
    return {"status": "halt" if halt else "ok", **op,
            "integrity_manifest": {**written, "schema_version": man["schema_version"],
                                   "input_inventory": man["input_inventory"],
                                   "unresolved_integrity_defects": man["unresolved_integrity_defects"],
                                   "windows": sorted(man["windows"]),
                                   "final_inventory_pinned": (read_pin(store) or {}).get("inventory_sha256")}}


def main(argv: Optional[Sequence[str]] = None, *, protocol_dir: Path = PROTOCOL_DIR) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("status", "finalize", "analyze"))
    p.add_argument("--store", type=Path, required=True)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--eligible-games", type=Path, help="eligible-games JSON list")
    src.add_argument("--ledger", type=Path, help="independent eligible-games ledger directory (task 5A)")
    p.add_argument("--freeze-utc", required=True, help="protocol freeze time (commit time of protocol-1)")
    p.add_argument("--as-of", required=True, help="analysis date; outcomes finalized after it are not read")
    p.add_argument("--out", type=Path, help="analysis directory (default STORE/analysis)")
    a = p.parse_args(argv)
    try:
        freeze, as_of = snaps.parse_time(a.freeze_utc), snaps.parse_time(a.as_of)
    except ValueError as exc:
        p.error(str(exc))
    try:
        if a.mode == "status":
            r = status(a.store, a.eligible_games, freeze, as_of, protocol_dir, ledger=a.ledger)
        elif a.mode == "finalize":
            r = finalize(a.store, a.eligible_games, freeze, as_of, protocol_dir, ledger=a.ledger)
        else:
            r = analyze(a.store, a.eligible_games, freeze, as_of, a.out, protocol_dir, ledger=a.ledger)
        code = EXIT_INTEGRITY if r["status"] == "halt" else EXIT_OK
    except Refused as exc:
        r, code = {"status": exc.status, "reason": exc.reason}, exc.code
    except (OSError, ValueError, KeyError) as exc:
        r, code = {"status": "input_invalid", "reason": f"{type(exc).__name__}: {exc}"}, EXIT_REFUSED
    print(json.dumps({**r, "exit_code": code}, indent=2, sort_keys=True, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
