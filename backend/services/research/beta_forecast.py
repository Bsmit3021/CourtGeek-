"""Beta Forecast Lab: an isolated display path for experimental player-stat estimates. RESEARCH_ONLY.

Separate from the frozen research record path on purpose (protocol-1's `pregame-prediction-*` records
are untouched). This module owns three things:

  * `research_gate` — the narrow gate protocol-1 justifies: a reconciliation failure may be tolerated
    ONLY when every failing finding is suppressible and suppressed by the quarantine, and every other
    integrity check passes. The original validator is never modified or re-run with softer rules.
  * `issuance` — honest timing. A forecast issued before tip-off is `pregame`; one issued after is
    `late_issued_historical_data_estimate` and is never called a pregame forecast or backdated.
  * `build` / `write_once` — the `beta-forecast-1` artifact the dashboard reads.

Nothing here retrains, refits or re-reads a model. The target game's own result can never enter an
input: features close at tip-off minus the 4 h post-game lag, which is enforced upstream by
`player_features`, and this module reads no statistic of the game being forecast.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from backend.services.research import forecast_quarantine as fq
from backend.services.research import pregame_snapshots as snaps

SCHEMA = "beta-forecast-1"
LABEL = "RESEARCH_ONLY"
DISCLAIMER = "BETA — EXPERIMENTAL MODEL ESTIMATES"
#: Said in full wherever the estimates are shown. Deliberately makes no accuracy claim.
NOT_VALIDATED = ("Step 8D.1 returned INCONCLUSIVE: these models are not validated for use. "
                 "No calibrated probability, confidence level or accuracy figure is claimed.")
PREGAME = "pregame"
LATE = "late_issued_historical_data_estimate"
STATS = ("pts", "reb", "ast")
#: Integrity checks whose failures the quarantine can suppress. Anything else refuses the run.
SUPPRESSIBLE_CHECKS = ("team_rebounds_assists", "team_points", "team_minutes")


class GateRefused(Exception):
    """A failure the quarantine does not cover, or an unrelated integrity failure."""


def research_gate(validation: Dict[str, Any], quarantine: fq.Quarantine) -> Dict[str, Any]:
    """Decide whether experimental inference may proceed. Raises `GateRefused` when it may not.

    Permitted only when ALL of:
      1. every integrity failure names a reconciliation check (nothing structural);
      2. every failing finding is in the quarantine's in-scope triples, so a feature built from it
         resolves to None rather than to a number;
      3. every other validator output is empty — foreign keys, duplicates, identity, leakage and
         unverified zero-minute rows all clean.
    """
    failures = list(validation.get("integrity_failures") or [])
    findings = list(validation.get("team_game_findings") or [])
    other = {k: v for k, v in validation.items()
             if k not in ("ok", "integrity_failures", "team_game_findings") and v}
    names = sorted({f.split(":", 1)[0].strip() for f in failures})
    unrelated = [n for n in names if n not in SUPPRESSIBLE_CHECKS]
    failing = set(fq._failing_triples(findings))
    uncovered = sorted(failing - set(quarantine.triples) - set(quarantine.out_of_scope))

    decision = {"integrity_failures": failures, "failing_checks": names,
                "unrelated_failures": unrelated, "other_validator_findings": sorted(other),
                "quarantined_triples": len(quarantine.triples),
                "uncovered_findings": [list(t) for t in uncovered],
                "out_of_scope_findings": [list(t) for t in quarantine.out_of_scope],
                "original_validator_verdict": validation.get("ok")}
    if other:
        raise GateRefused(f"unrelated validator findings: {sorted(other)}")
    if unrelated:
        raise GateRefused(f"integrity failure outside the reconciliation checks: {unrelated}")
    if uncovered:
        raise GateRefused(f"failing findings not covered by the quarantine: {uncovered}")
    if quarantine.out_of_scope:
        # nothing suppresses a stat the opponent-context builder does not read, so it cannot be
        # proven harmless: refuse rather than assume.
        raise GateRefused(f"failing findings the quarantine cannot suppress: "
                          f"{[list(t) for t in quarantine.out_of_scope]}")
    decision["permitted"] = True
    decision["basis"] = ("protocol-1 quarantine_exception: affected team and its opponents' "
                         "PTS/REB/AST abstain until a reviewed manifest entry exists")
    return decision


def issuance(tipoff: datetime, issued_at: datetime) -> Dict[str, Any]:
    """Honest timing for one game. Never backdated: `issued_at` is the real clock reading."""
    before = issued_at < tipoff
    minutes = round((tipoff - issued_at).total_seconds() / 60, 1)
    return {"mode": PREGAME if before else LATE,
            "issued_at_utc": snaps.iso(issued_at), "scheduled_tipoff_utc": snaps.iso(tipoff),
            "minutes_before_tipoff": minutes if before else None,
            "minutes_after_tipoff": None if before else abs(minutes),
            "authentic_pregame": before,
            "note": None if before else ("Issued after tip-off from pre-cutoff historical data only. "
                                         "This is not a pregame forecast and is not a live forecast.")}


def build(*, games: Sequence[Dict[str, Any]], issued_at: datetime, warehouse_sha256: str,
          model_provenance: Dict[str, Any], gate: Dict[str, Any],
          quarantine: fq.Quarantine) -> Dict[str, Any]:
    """The artifact the dashboard reads. `games` carry their players already shaped by the caller."""
    displayed = sum(1 for g in games for p in g["players"] for s in STATS
                    if (p["stats"][s].get("value") is not None))
    withheld = sum(1 for g in games for p in g["players"] for s in STATS
                   if p["stats"][s].get("value") is None)
    doc = {
        "schema_version": SCHEMA, "label": LABEL, "disclaimer": DISCLAIMER, "not_validated": NOT_VALIDATED,
        "generated_at_utc": snaps.iso(issued_at),
        "warehouse_sha256": warehouse_sha256,
        "model_provenance": dict(model_provenance),
        "gate": dict(gate),
        "quarantine": quarantine.record(),
        "counts": {"games": len(games),
                   "players": sum(len(g["players"]) for g in games),
                   "stat_estimates_generated": displayed + withheld,
                   "stat_estimates_displayed": displayed,
                   "stat_estimates_withheld": withheld,
                   "pregame_games": sum(1 for g in games if g["timing"]["mode"] == PREGAME),
                   "late_issued_games": sum(1 for g in games if g["timing"]["mode"] == LATE)},
        "games": list(games),
    }
    doc["forecast_sha256"] = forecast_sha256(doc)
    return doc


def forecast_sha256(doc: Dict[str, Any]) -> str:
    return hashlib.sha256(snaps.canonical({k: v for k, v in doc.items()
                                           if k != "forecast_sha256"}).encode()).hexdigest()


def verify(doc: Dict[str, Any]) -> bool:
    return (doc.get("schema_version") == SCHEMA and doc.get("disclaimer") == DISCLAIMER
            and doc.get("forecast_sha256") == forecast_sha256(doc)
            and all(g["timing"]["mode"] in (PREGAME, LATE) for g in doc.get("games") or [])
            and all(g["timing"]["authentic_pregame"] is (g["timing"]["mode"] == PREGAME)
                    for g in doc.get("games") or []))


def write_once(path: Path, doc: Dict[str, Any]) -> Path:
    """O_EXCL + 0444: a forecast is never rewritten, so a later run cannot restate an earlier one."""
    if not verify(doc):
        raise ValueError("beta forecast does not verify")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    return p


def stat_cell(value: Optional[float], reason: Optional[str]) -> Dict[str, Any]:
    """One statistic. A withheld statistic carries no number and states why."""
    return {"value": None if value is None else round(float(value), 2),
            "reason": reason if value is None else None}
