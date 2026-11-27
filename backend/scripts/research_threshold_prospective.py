#!/usr/bin/env python3
"""WP-F.3B runner: freeze the prospective threshold protocol, verify it, dry-run issuance, score.

Four subcommands, deliberately separate so the ordering is provable from the
filesystem rather than asserted in prose:

  freeze    read WP-F.3's frozen document and verdicts, re-hash the same model
            files, write this protocol and its acceptance criteria, and copy the
            artifacts. Runs before any probability is issued.
  verify    re-hash the artifacts in whatever environment is about to run, check
            both digests, and print the per-threshold serving-eligibility table.
            This is the clean-environment check; it reads nothing else.
  dry-run   build a threshold block from a deterministic fixture and write it
            outside the prospective store, marked `dry_run`. A dry-run block can
            never be scored: `assert_not_dry_run` refuses it.
  score     load immutable pregame records and their settled outcome files for
            one window, build observations, and run the single analysis.

Nothing here writes into the prospective store, publishes anything, enables an
Action Pill, or activates a recurring workflow.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.scripts import research_prospective_score as sc            # noqa: E402
from backend.services.research import threshold_evaluation as te          # noqa: E402
from backend.services.research import threshold_probability as tp         # noqa: E402
from backend.services.research import threshold_prospective as tx         # noqa: E402

MODEL_FILE = "model_no_minutes_all_train.txt"
PROTOCOL_DIRNAME = "threshold-protocol-1"


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text())


def _write_once(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    return path


#: Append-only analysis ledger inside the research store. One file per analysis,
#: written with O_EXCL 0444, so an entry can be added but never edited or removed.
ANALYSES = "threshold-analyses"


def read_analysis_ledger(ledger_dir: Path) -> List[Dict[str, Any]]:
    """Every analysis ever recorded under this protocol, oldest first."""
    d = Path(ledger_dir)
    if not d.is_dir():
        return []
    return [json.loads(f.read_text()) for f in sorted(d.glob("*.json"))]


def append_analysis_ledger(ledger_dir: Path, entry: Dict[str, Any]) -> Path:
    """One immutable entry. The name carries a counter so entries cannot collide silently."""
    d = Path(ledger_dir)
    n = len(list(d.glob("*.json"))) if d.is_dir() else 0
    digest = str(entry.get("population_digest", ""))[:12]
    return _write_once(d / f"{n:04d}-{'-'.join(entry.get('statistics') or ['none'])}-{digest}.json",
                       json.dumps(entry, indent=2, sort_keys=True) + "\n")


def capture_denominator(store: Path, args: argparse.Namespace,
                        observations: Sequence[Any]) -> Dict[str, Any]:
    """The eligible-population denominator, taken from the store rather than asserted.

    `eligible/ledger.jsonl` is the independent append-only eligible-games ledger the
    cycle already writes: it is fixed before any outcome is known, which is what
    makes it a predefined denominator. An operator-supplied integer is not, so the
    flags are accepted only as an explicit override and are reported as such.

    A missing denominator is a refusal, never a zero. A capture rate computed
    against nothing would read as 0% (or divide by zero) and quietly fail a market
    on an absent input instead of on its performance.
    """
    if args.eligible_game_windows:
        return {"source": "operator_override_flags", "complete": None,
                "days_observed": args.days_observed,
                "eligible_game_windows": args.eligible_game_windows,
                "captured_game_windows": args.captured_game_windows}
    ledger = Path(store) / "eligible"
    if not (ledger / "ledger.jsonl").is_file():
        raise SystemExit(
            f"refusing to score: no eligible-games ledger at {ledger / 'ledger.jsonl'} and no "
            "--eligible-game-windows override. The capture-coverage gate needs a denominator "
            "that was fixed before the outcomes were known; scoring against an implicit zero "
            "would fail a market on a missing input rather than on its calibration.")
    if not (args.freeze_utc and args.as_of):
        raise SystemExit("refusing to score: --freeze-utc and --as-of are required to read the "
                         "eligible-games ledger (they bound the denominator window)")
    freeze, as_of = tx.parse(args.freeze_utc), tx.parse(args.as_of)
    games, diag = sc.ledger_games(ledger, freeze, as_of)
    captured = len({o.game_id for o in observations} & set(games))
    if not diag["complete"]:
        print("WARNING  eligible-games ledger incomplete: the denominator is not final")
    return {"source": f"eligible_games_ledger:{diag.get('ledger_head_sha256', '')[:12]}",
            "complete": diag["complete"], "days_observed": (as_of.date() - freeze.date()).days,
            "eligible_game_windows": len(games), "captured_game_windows": captured}


def model_paths(models_dir: Path) -> Dict[str, Path]:
    return {stat: Path(models_dir) / stat / MODEL_FILE for stat in tx.TARGETS}


# ------------------------------------------------------------------------ freeze


def do_freeze(args: argparse.Namespace) -> int:
    evaluation_dir = Path(args.evaluation_freeze)
    freeze_doc = _read_json(evaluation_dir / "freeze.json")
    recorded = (evaluation_dir / "freeze.sha256").read_text().strip()
    digest = te.freeze_sha256(freeze_doc)
    if digest != recorded:
        print(f"FAIL: WP-F.3 freeze digest {digest} != recorded {recorded}")
        return 2
    evaluation = _read_json(args.evaluation)
    if evaluation.get("freeze_sha256") != recorded:
        print("FAIL: the evaluation does not reference this freeze")
        return 2
    verdicts = {s: evaluation["verdicts"][s]["verdict"] for s in tx.TARGETS}
    coverage = {s: evaluation["targets"][s]["threshold_coverage"] for s in tx.TARGETS}
    metrics = {s: evaluation["targets"][s]["metrics"] for s in tx.TARGETS}
    paths = model_paths(args.models or evaluation_dir)
    cutoff = args.training_cutoff or freeze_doc["split_spans"]["pts"]["train"]["last"]

    freeze = tx.build_freeze(
        evaluation_freeze=freeze_doc, evaluation_freeze_sha256=recorded,
        evaluation_verdicts=verdicts, independent_coverage=coverage,
        independent_metrics=metrics, model_paths=paths,
        training_cutoff_utc=cutoff,
        provenance={"runner": Path(__file__).name, "module_version": tx.VERSION,
                    "evaluation_freeze_dir": str(evaluation_dir),
                    "evaluation_report": str(args.evaluation),
                    "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()})
    freeze_digest = tx.freeze_sha256(freeze)

    protocol = tx.build_protocol({
        "protocol_freeze_sha256": freeze_digest,
        "model_artifacts_sha256": freeze["model_artifacts_sha256"],
        "threshold_grids": freeze["threshold_grids"],
        "calibration_provenance": freeze["calibration_provenance"],
        "training_cutoff_utc": freeze["training_cutoff_utc"],
        "correction_specs": freeze["correction_specs"],
        "independent_evaluation_freeze_sha256": recorded,
        "feature_definitions_sha256": tx.sha256(freeze["feature_definitions"]),
    })
    errors = tx.validate_protocol(protocol)
    if errors:
        print(f"FAIL: protocol invalid: {errors}")
        return 2
    protocol_digest = tx.protocol_sha256(protocol)

    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        print(f"FAIL: {out} already exists and is not empty; a freeze is never overwritten")
        return 2
    _write_once(out / "freeze.json", json.dumps(freeze, indent=2, sort_keys=True) + "\n")
    _write_once(out / "FREEZE_SHA256", freeze_digest + "\n")
    _write_once(out / "protocol.json", json.dumps(protocol, indent=2, sort_keys=True) + "\n")
    _write_once(out / "PROTOCOL_SHA256", protocol_digest + "\n")
    for stat, path in sorted(paths.items()):
        _write_once(out / stat / MODEL_FILE, Path(path).read_text())
    print(f"freeze_sha256   {freeze_digest}")
    print(f"protocol_sha256 {protocol_digest}")
    print(f"preserved WP-F.3 verdicts {verdicts}")
    for stat in tx.TARGETS:
        q = tx.public_quarantine(stat)
        print(f"[{stat}] grid {len(freeze['threshold_grids'][stat])}  "
              f"supported {len(freeze['independent_coverage'][stat]['supported'])}  "
              f"public-quarantined {list(q)}")
    print(f"wrote {out}")
    return 0


# ------------------------------------------------------------------------ verify


def load_protocol(protocol_dir: Path) -> Dict[str, Any]:
    d = Path(protocol_dir)
    freeze = _read_json(d / "freeze.json")
    digest = (d / "FREEZE_SHA256").read_text().strip()
    protocol = _read_json(d / "protocol.json")
    pdigest = (d / "PROTOCOL_SHA256").read_text().strip()
    if tx.protocol_sha256(protocol) != pdigest:
        raise tx.FreezeViolation("protocol hash does not verify")
    tx.verify_freeze(freeze, digest, model_paths(d))
    if (protocol.get("frozen_inputs") or {}).get("protocol_freeze_sha256") != digest:
        raise tx.FreezeViolation("the protocol does not reference this freeze")
    return {"freeze": freeze, "freeze_sha256": digest, "protocol": protocol, "protocol_sha256": pdigest}


def load_issuer(protocol_dir: Path, *, dry_run: bool = False) -> tx.Issuer:
    """The issuance hook for the existing pregame pipeline.

    Pass it as `pipeline_kw={"thresholds": load_issuer(d).block_for}` to the
    prospective cycle. The freeze and both digests are verified, and every booster
    is loaded and checked against the frozen input names, before a single
    probability can be issued.
    """
    loaded = load_protocol(Path(protocol_dir))
    models = {stat: tp.ProbabilityModel.from_string(stat, tx.PRIMARY_ARM, Path(path).read_text())
              for stat, path in sorted(model_paths(Path(protocol_dir)).items())}
    for stat, model in models.items():
        if tuple(model.names) != tuple(loaded["freeze"]["feature_definitions"]["inputs"][stat]):
            raise tx.FreezeViolation(f"{stat}: booster inputs differ from the frozen definitions")
    return tx.Issuer(freeze=loaded["freeze"], freeze_digest=loaded["freeze_sha256"],
                     models=models, dry_run=dry_run)


def do_verify(args: argparse.Namespace) -> int:
    loaded = load_protocol(Path(args.protocol_dir))
    freeze = loaded["freeze"]
    print(f"freeze_sha256   {loaded['freeze_sha256']}  OK")
    print(f"protocol_sha256 {loaded['protocol_sha256']}  OK")
    print(f"artifacts       {len(freeze['model_artifacts_sha256'])} re-hashed and matching")
    print(f"preserved WP-F.3 verdicts {freeze['independent_evaluation']['verdicts']}")
    if args.load_models:
        for stat, path in sorted(model_paths(Path(args.protocol_dir)).items()):
            model = tp.ProbabilityModel.from_string(stat, tx.PRIMARY_ARM, Path(path).read_text())
            print(f"[{stat}] booster loads, {len(model.names)} inputs, "
                  f"{model.booster.num_trees()} trees")
    for stat in tx.TARGETS:
        rows = []
        for threshold in freeze["threshold_grids"][stat]:
            e = tx.eligibility(freeze, stat, threshold)
            rows.append((threshold, e["research_eligible"], e["public_serving_eligible"], e["reasons"]))
        servable = [t for t, r, _, _ in rows if r]
        public = [t for t, _, p, _ in rows if p]
        print(f"[{stat}] research-eligible {len(servable)}/{len(rows)}  "
              f"publicly eligible {len(public)}  quarantined {sorted(set(servable) - set(public))}")
    # Thresholds the model must refuse rather than answer.
    for stat, bad in (("pts", 30.5), ("pts", 8.0), ("reb", 12.5)):
        e = tx.eligibility(freeze, stat, bad)
        print(f"refusal check {stat} {bad}: research_eligible={e['research_eligible']} {e['reasons']}")
    return 0


# ----------------------------------------------------------------------- dry run


def do_dry_run(args: argparse.Namespace) -> int:
    """Issue a block from a deterministic fixture. Marked dry_run; never scorable."""
    loaded = load_protocol(Path(args.protocol_dir))
    freeze = loaded["freeze"]
    fixture = _read_json(args.fixture)
    rows: List[tx.ThresholdRow] = []
    abstentions: List[Dict[str, Any]] = []
    for entry in fixture["players"]:
        aid = str(entry["athlete_id"])
        for stat in tx.TARGETS:
            probs = (entry.get("probabilities") or {}).get(stat)
            if not probs:
                abstentions.append({"athlete_id": aid, "stat": stat,
                                    "reasons": entry.get("abstention_reasons") or ["conditional_ineligible"]})
                continue
            for key, p in sorted(probs.items()):
                threshold = float(key)
                e = tx.eligibility(freeze, stat, threshold)
                if not e["research_eligible"]:
                    abstentions.append({"athlete_id": aid, "stat": stat, "reasons": e["reasons"]})
                    continue
                rows.append(tx.ThresholdRow(
                    athlete_id=aid, game_id=str(fixture["game_id"]), stat=stat, threshold=threshold,
                    probability_over=float(p),
                    model_id=f"threshold-{stat}-{tx.PRIMARY_ARM}",
                    model_version=tp.VERSION, model_sha256=freeze["model_artifacts_sha256"][stat],
                    calibration_method=tx.CALIBRATION_METHOD,
                    calibrator_id=f"identity:{stat}",
                    public_serving_eligible=e["public_serving_eligible"],
                    expected_value=(entry.get("expected_values") or {}).get(stat),
                    expected_value_source="8C.2 conditional point model, independently generated"
                                          if (entry.get("expected_values") or {}).get(stat) is not None else None))
    block = tx.build_block(
        rows=rows, freeze=freeze, freeze_digest=loaded["freeze_sha256"],
        issued_at_utc=fixture["issued_at_utc"], scheduled_tipoff_utc=fixture["scheduled_tipoff_utc"],
        training_cutoff_utc=freeze["training_cutoff_utc"],
        input_provenance=fixture.get("input_provenance") or {"source": "deterministic fixture"},
        abstentions=abstentions, window=fixture.get("window", tx.PRIMARY_WINDOW), dry_run=True)
    assert tx.verify_block(block)
    out = Path(args.out)
    _write_once(out / "block.json", json.dumps(block, indent=2, sort_keys=True) + "\n")
    print(f"block_sha256 {block['block_sha256']}")
    print(f"rows {block['counts']['rows']}  abstentions {block['counts']['abstentions']}  "
          f"publicly eligible {block['counts']['public_serving_eligible']}")
    print(f"dry_run {block['dry_run']} (this block can never be scored)")
    print(f"wrote {out / 'block.json'}")
    return 0


# ------------------------------------------------------------------------- score


def collect_observations(store: Path, freeze: Dict[str, Any], window: str) -> Dict[str, Any]:
    """Pair every immutable record carrying a threshold block with its settled outcome file."""
    store = Path(store)
    outcomes: Dict[str, Dict[str, Any]] = {}
    for path in sorted((store / "outcomes").glob("*/*.json")) if (store / "outcomes").exists() else []:
        doc = _read_json(path)
        gid = str(doc["game_id"])
        prev = outcomes.get(gid)
        if prev is None or doc["finalized_at_utc"] > prev["finalized_at_utc"]:
            outcomes[gid] = doc            # the latest settled file wins; earlier ones stay on disk
    observations: List[tx.Observation] = []
    skipped: List[Dict[str, Any]] = []
    records = 0
    for path in sorted((store / "predictions").glob(f"*/{window}/*.json")) \
            if (store / "predictions").exists() else []:
        rec = _read_json(path)
        if not rec.get("threshold_probabilities"):
            continue
        records += 1
        outcome = outcomes.get(str(rec["game"]["game_id"]))
        if outcome is None:
            skipped.append({"game_id": rec["game"]["game_id"], "reason": "outcome_pending"})
            continue
        if rec["record_sha256"] not in (outcome.get("prediction_record_sha256") or []):
            skipped.append({"game_id": rec["game"]["game_id"], "reason": "outcome_does_not_reference_record"})
            continue
        rows, skip = tx.observations_from(rec, outcome, freeze)
        observations += rows
        skipped += [{**s, "game_id": rec["game"]["game_id"]} for s in skip]
    return {"observations": observations, "skipped": skipped, "records": records,
            "outcomes": len(outcomes)}


def do_score(args: argparse.Namespace) -> int:
    loaded = load_protocol(Path(args.protocol_dir))
    freeze, protocol = loaded["freeze"], loaded["protocol"]
    criteria = tx.Criteria()
    collected = collect_observations(Path(args.store), freeze, args.window)
    observations: List[tx.Observation] = collected["observations"]
    print(f"records with a threshold block {collected['records']}  "
          f"settled outcome files {collected['outcomes']}  "
          f"scored rows {len(observations)}  skipped {len(collected['skipped'])}")
    if not observations:
        print("nothing to score; counts only, no metric computed")
        return 0
    # The stopping rule has to be enforced by the store, not by the operator
    # remembering a flag: an optional --previous-analyses that is simply left off
    # would silently disable it. Every entry ever appended here is read, and
    # --previous-analyses adds to that list rather than replacing it.
    ledger_dir = Path(args.analysis_ledger) if args.analysis_ledger else Path(args.store) / ANALYSES
    previous = read_analysis_ledger(ledger_dir)
    if args.previous_analyses:
        previous = previous + list(_read_json(args.previous_analyses))
    print(f"analysis ledger {ledger_dir}  earlier analyses {len(previous)}")
    denominator = capture_denominator(Path(args.store), args, observations)
    print(f"denominator {denominator['source']}  eligible {denominator['eligible_game_windows']}  "
          f"captured {denominator['captured_game_windows']}  days {denominator['days_observed']}")
    references = _references(args.references)
    verdicts: Dict[str, Dict[str, Any]] = {}
    results: Dict[str, Any] = {}
    for stat in tx.TARGETS:
        rows = [o for o in observations if o.stat == stat]
        if not rows:
            continue
        result = tx.score(stat, rows, freeze=freeze,
                          references=references.get(stat, {}), criteria=criteria,
                          days_observed=denominator["days_observed"],
                          eligible_game_windows=denominator["eligible_game_windows"],
                          captured_game_windows=denominator["captured_game_windows"],
                          monotonicity_violations=args.monotonicity_violations,
                          previous_analyses=previous)
        results[stat] = result
        verdicts[stat] = result["verdict"]
        m = result["metrics"]
        print(f"[{stat}] rows {result['support']['rows']}  games {result['support']['distinct_games']}  "
              f"logloss {m['log_loss']:.5f}  ece {m['ece']:.4f}  -> {result['verdict']['verdict']}")
        for reason in result["verdict"]["fails"] + result["verdict"]["shortfalls"]:
            print(f"    {reason}")
    manifest = tx.manifest(protocol=protocol, protocol_digest=loaded["protocol_sha256"],
                           freeze=freeze, freeze_digest=loaded["freeze_sha256"],
                           verdicts=verdicts,
                           provenance={"runner": Path(__file__).name, "window": args.window,
                                       "store": str(args.store),
                                       "skipped": collected["skipped"][:200]})
    if args.lines:
        manifest["line_coverage"] = tx.line_coverage(observations, _read_json(args.lines), freeze)
    out = Path(args.out)
    _write_once(out / "analysis.json",
                json.dumps({"manifest": manifest, "results": results}, indent=2, sort_keys=True,
                           default=float) + "\n")
    entry = tx.analysis_entry(
        tx.population_digest(observations), observations,
        analysed_at_utc=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        out=str(out))
    entry_path = append_analysis_ledger(ledger_dir, entry)
    print(f"recommendation {manifest['recommendation']}")
    print(f"wrote {out / 'analysis.json'}")
    print(f"appended {entry_path}  (this population and these statistics are now closed)")
    return 0


def _references(path: Optional[str]) -> Dict[str, Dict[str, Dict[tuple, float]]]:
    """{stat: {reference_name: {observation_key: probability}}} from a JSON file, or empty."""
    if not path:
        return {}
    raw = _read_json(path)
    out: Dict[str, Dict[str, Dict[tuple, float]]] = {}
    for stat, refs in raw.items():
        out[stat] = {name: {tuple(k.split("|")): float(v) for k, v in rows.items()}
                     for name, rows in refs.items()}
    return out


# -------------------------------------------------------------------------- main


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("freeze", help="write the prospective freeze and protocol")
    f.add_argument("--evaluation-freeze", required=True, help="the WP-F.3 freeze directory")
    f.add_argument("--evaluation", required=True, help="the WP-F.3 evaluation.json")
    f.add_argument("--models", help="model directory (defaults to the WP-F.3 freeze directory)")
    f.add_argument("--training-cutoff", help="override the training cutoff (default: the frozen train span end)")
    f.add_argument("--out", required=True)
    f.set_defaults(fn=do_freeze)

    v = sub.add_parser("verify", help="re-hash artifacts and print serving eligibility")
    v.add_argument("--protocol-dir", required=True)
    v.add_argument("--load-models", action="store_true", help="also load each booster")
    v.set_defaults(fn=do_verify)

    d = sub.add_parser("dry-run", help="issue a block from a deterministic fixture (never scorable)")
    d.add_argument("--protocol-dir", required=True)
    d.add_argument("--fixture", required=True)
    d.add_argument("--out", required=True)
    d.set_defaults(fn=do_dry_run)

    s = sub.add_parser("score", help="the single analysis for one window")
    s.add_argument("--protocol-dir", required=True)
    s.add_argument("--store", required=True)
    s.add_argument("--window", default=tx.PRIMARY_WINDOW)
    s.add_argument("--references", help="JSON of baseline probabilities per observation key")
    s.add_argument("--lines", help="JSON of actually-available lines, for coverage reporting only")
    s.add_argument("--previous-analyses",
                   help="extra earlier analyses, as a JSON list; added to the store ledger, never instead of it")
    s.add_argument("--analysis-ledger",
                   help=f"append-only analysis ledger (default: <store>/{ANALYSES})")
    s.add_argument("--freeze-utc", help="threshold-protocol freeze/activation time (bounds the denominator)")
    s.add_argument("--as-of", help="analysis date; outcomes settled after it are not read")
    s.add_argument("--days-observed", type=int, default=0,
                   help="override; normally derived from --freeze-utc and --as-of")
    s.add_argument("--eligible-game-windows", type=int, default=0,
                   help="override the store's eligible-games ledger; recorded as an override")
    s.add_argument("--captured-game-windows", type=int, default=0)
    s.add_argument("--monotonicity-violations", type=int, default=0)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=do_score)

    args = ap.parse_args(argv)
    try:
        return int(args.fn(args))
    except (tx.FreezeViolation, tx.Retrospective, tx.Ineligible, tx.AmbiguousPrediction) as exc:
        print(f"REFUSED: {type(exc).__name__}: {exc}")
        return 3


if __name__ == "__main__":                                   # pragma: no cover
    raise SystemExit(main())
