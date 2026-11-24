"""Step 8D.3E: end-to-end pregame pipeline (snapshot -> top-up -> frozen inference -> immutable record). DRY RUN.

    # record the sources an existing snapshot needs (read-only ESPN GETs; scratch only)
    .venv/bin/python -m backend.scripts.research_pregame_pipeline capture --snapshot SNAP --base WH --fixtures DIR

    # run end to end from recorded sources (offline)
    .venv/bin/python -m backend.scripts.research_pregame_pipeline run --snapshot SNAP --base WH --fixtures DIR \
        --store STORE --work DIR [--replay]

    # prospective run on a dated immutable warehouse release (pregame-prediction-5; read-only GitHub GETs)
    .venv/bin/python -m backend.scripts.research_pregame_pipeline release --snapshot SNAP --fixtures DIR \
        --store STORE --work DIR --cache DIR --repo OWNER/NAME --game-id ID --tipoff ISO --window T-90|T-30

Reuses 8D.3A (snapshot verification/store), 8D.3C (frozen models, features, freshness gate, records)
and 8D.3D (verified copy-only top-up). Every step writes an event to an append-only ledger shard.

Authenticity: a record is `authentic_pregame` only if the snapshot, every source and the inference
itself are all before tip-off. `--replay` re-runs after the fact; its records go to replays/ and
are labelled `offline_replay` with the timestamps that make them so. Nothing is backdated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_pregame_inference as inf  # noqa: E402
from backend.scripts import research_pregame_snapshot as collector  # noqa: E402
from backend.scripts import research_warehouse_topup as rt  # noqa: E402
from backend.scripts.build_roster_index import TEAMS_URL  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.espn.client import current_season  # noqa: E402
from backend.services.research import pregame_inference as pi  # noqa: E402
from backend.services.research import pregame_snapshots as snaps  # noqa: E402
from backend.services.research import threshold_prospective as tx  # noqa: E402
from backend.services.research import warehouse_release as wr  # noqa: E402
from backend.services.research import warehouse_topup as wt  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

VERSION = "pregame-pipeline-8d3e.1"
STATS = ("pts_conditional", "reb_conditional", "ast_conditional")


# --------------------------------------------------------------------------- sources


@dataclass
class Sources:
    schedule: Callable[[str], Optional[wt.Fetched]]
    event: Callable[[str], Optional[wt.Fetched]]
    summary: Callable[[str], Optional[wt.Fetched]]


def fixture_sources(d: Path) -> Sources:
    return Sources(schedule=lambda t: rt._load(d, f"schedule_{t}.json"), event=lambda g: rt._load(d, f"event_{g}.json"),
                   summary=lambda g: rt._load(d, f"summary_{g}.json"))


def capture(snapshot: Path, base: Path, fixtures: Path) -> Dict[str, Any]:
    """Record (read-only) every source the pipeline needs for an existing snapshot."""
    fixtures.mkdir(parents=True, exist_ok=False)
    snap = json.loads(snapshot.read_text())
    wh = inf.load_warehouse(base, v.load_coverage_manifest(), pe.load_correction_specs())
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], wh["opponent"], wh["rows"], wh["espn_to_wh"])
    g = snap["game"]
    tip = snaps.parse_time(g["scheduled_tipoff_utc"])
    teams = involved_teams(snap, hist, tip)
    season = current_season()
    for t in sorted(teams):
        rt._save(fixtures, f"schedule_{t}.json", collector.get(f"{TEAMS_URL}/{t}/schedule", season=season))
        time.sleep(0.2)
    scheds = {t: pi.schedule_games(rt._load(fixtures, f"schedule_{t}.json").payload) for t in (g["home_team_id"], g["away_team_id"])}
    need, _ = wt.required_games(scheds, tip, g["game_id"])
    ro = v.open_read_only(base)
    plan = wt.classify(ro.conn, need, wh["espn_to_wh"])
    ro.conn.close()
    todo = sorted(x for x, p in plan.items() if p["state"] in ("absent", "games_row_only"))
    for gid in todo:
        rt._save_event(fixtures, gid, need[gid]["start"])
        rt._save(fixtures, f"summary_{gid}.json", collector.get(rt.SUMMARY_URL, event=gid))
        time.sleep(0.3)
    return {"snapshot": str(snapshot), "teams": sorted(teams), "missing_games": todo}


def involved_teams(snap, hist, tip) -> set:
    teams = {snap["game"]["home_team_id"], snap["game"]["away_team_id"]}
    for p in snap["players"]:
        w = hist.wh(p["team_id"])
        if w is not None:
            teams |= {hist.espn(t) for t in pi.prior_teams(p["athlete_id"], hist, w, tip - pf.POSTGAME_LAG)} - {None}
    return teams


# --------------------------------------------------------------------------- availability


def availability(rec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """complete = P(play) + minutes + PTS/REB/AST; partial = some of those; abstained = none."""
    out = []
    for p in rec["players"]:
        pr = p.get("predictions") or {}
        cond = pr.get("conditional_on_playing") or {}
        have = {"participation": "participation_probability" in pr, "minutes": "minutes_conditional_median_l1" in cond,
                **{s.split("_")[0]: s in cond for s in STATS}}
        state = "complete" if all(have.values()) else "abstained" if not any(have.values()) else "partial"
        team = rec["freshness"].get(p["team_id"], {})
        out.append({"athlete_id": p["athlete_id"], "team_id": p["team_id"], "availability": state, "outputs": have,
                    "own_team_history": team.get("status"), "reasons": p.get("abstention_reasons") or [],
                    "flags": p.get("flags") or [], "espn_injury_status": p["source_status"]["espn_injury_status"]})
    return out


def counts(report: List[Dict[str, Any]]) -> Dict[str, int]:
    c = {"complete": 0, "partial": 0, "abstained": 0}
    for r in report:
        c[r["availability"]] += 1
    return c


# --------------------------------------------------------------------------- pipeline


def _write_once(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n")


def run_pipeline(snapshot: Path, store_root: Path, base: Path, work: Path, sources: Sources, *,
                 expected_base_sha: Optional[str], replay: bool = False,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 validator: Optional[wt.Validator] = None, manifest=None, specs=None, frozen=None,
                 release: Optional[wr.Resolved] = None, window_pin: Optional[Dict[str, Any]] = None,
                 thresholds: Optional[Callable[..., Optional[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """`release` (from `run_pipeline_release`) makes the record pregame-prediction-5; `base` must then be
    the release's verified cache file. Without it the record is the B1–B3 pregame-prediction-4.

    `thresholds` (WP-F.3B) is an optional callable (record, history, issued_at_utc) -> block
    or None. When it returns a block, the block is attached before the single O_EXCL write,
    so the record's own hash covers the issued probabilities and the record becomes
    pregame-prediction-6. Without it nothing about this pipeline changes."""
    t0 = time.time()
    started = clock()
    validator = validator or rt.validator()
    manifest = validator.manifest if manifest is None else manifest
    specs = pe.load_correction_specs() if specs is None else specs
    out: Dict[str, Any] = {"version": VERSION, "label": "RESEARCH_ONLY", "mode": "offline_replay" if replay else "pregame",
                           "started_at_utc": snaps.iso(started), "status": None}
    try:
        snap = json.loads(Path(snapshot).read_text())
        sid = snap.get("snapshot_sha256", "unknown")[:12]
    except (OSError, ValueError) as exc:
        return {**out, "status": "snapshot_unreadable", "error": str(exc)}
    ledger = snaps.Store(store_root, clock=clock, shard=f"pipeline-{started:%Y%m%dT%H%M%SZ}-{sid}")
    try:
        ledger.log("pipeline_started", snapshot=str(snapshot), mode=out["mode"], version=VERSION)
    except OSError as exc:
        return {**out, "status": "storage_failure", "error": f"ledger: {exc}"}

    def stop(status: str, **detail) -> Dict[str, Any]:
        ledger.log(status, **detail)
        return {**out, "status": status, **detail, "seconds": round(time.time() - t0, 1)}

    if not snaps.verify(snap):
        return stop("snapshot_invalid")
    g = snap["game"]
    tip = snaps.parse_time(g["scheduled_tipoff_utc"])
    out["game"] = g
    if not replay and clock() >= tip:
        return stop("post_tipoff_refused", tipoff=snaps.iso(tip))
    cov = snap.get("coverage") or {}
    if cov.get("rosters_missing"):
        ledger.log("roster_incomplete", rosters_missing=cov["rosters_missing"])
    if cov.get("injury_report", "ok") != "ok":
        ledger.log("injury_report_unavailable")

    # verified base warehouse
    if release is not None and (Path(base).resolve() != release.path.resolve()
                                or expected_base_sha != release.manifest["sqlite_sha256"]):
        return stop("warehouse_release_base_mismatch", base=str(base), release=release.tag)
    if not Path(base).is_file():
        return stop("warehouse_release_unavailable", base=str(base))
    base_sha = wt.sha256_file(base)
    if expected_base_sha and base_sha != expected_base_sha:
        return stop("warehouse_sha_mismatch", base_sha=base_sha, expected=expected_base_sha)
    base_check = wt.validate(base, validator)           # the same validator gates base and temp copy
    if not base_check["ok"]:
        return stop("warehouse_integrity_failed", validation=base_check)
    wh = inf.load_warehouse(base, manifest, specs)
    hist = pi.build_history(wh["verdicts"], wh["unknown"], wh["home"], wh["opponent"], wh["rows"], wh["espn_to_wh"])
    models, frozen_info = frozen or inf.frozen_models()
    ledger.log("verified", base_sha=base_sha, models=frozen_info["hashes"], team_map_size=len(wh["espn_to_wh"]))

    # sources: schedules for both sides and earlier teams of traded players
    fetched: Dict[str, Optional[wt.Fetched]] = {}
    for t in sorted(involved_teams(snap, hist, tip)):
        try:
            fetched[t] = sources.schedule(t)
        except Exception as exc:  # a failed request is an abstention, not a crash
            fetched[t] = None
            ledger.log("source_failure", source=f"schedule:{t}", error=str(exc))
        if fetched[t] is None:
            ledger.log("source_failure", source=f"schedule:{t}")
    schedules = {t: None if f is None else pi.schedule_games(f.payload) for t, f in fetched.items()}
    sides = {g["home_team_id"], g["away_team_id"]}
    used_times: List[str] = [snap["captured_at_utc"]] + [f.retrieved_at for f in fetched.values() if f is not None]

    # copy-only top-up
    def wrap(fn, kind):
        def get(gid):
            try:
                f = fn(gid)
            except Exception as exc:
                ledger.log("source_failure", source=f"{kind}:{gid}", error=str(exc))
                return None
            if f is not None:
                used_times.append(f.retrieved_at)
            return f
        return get
    try:
        res = wt.topup(base, work, expected_base_sha=base_sha, schedules={t: s for t, s in schedules.items() if t in sides},
                       cutoff=tip, target_game=g["game_id"], fetch_event=wrap(sources.event, "event"),
                       fetch_summary=wrap(sources.summary, "summary"), v=validator)
    except wt.TopupRefused as exc:
        return stop("topup_refused", reason=str(exc))
    except Exception as exc:  # interrupted ingestion: no inference on a half-built copy
        for p in Path(work).glob("stage-*.sqlite*"):
            p.unlink(missing_ok=True)
        return stop("ingestion_interrupted", error=f"{type(exc).__name__}: {exc}", base_unchanged=wt.sha256_file(base) == base_sha)
    ledger.log("topup_done", temp_sha=res.record["temp_warehouse_sha256"], added=[a["game_id"] for a in res.record["added_games"]],
               quarantined=res.record["quarantined"], record_sha=res.record["record_sha256"])
    if res.temp_path is None:
        return stop("temp_validation_failed", validation=res.record["final_validation"])

    # source-timestamp audit: nothing retrieved at/after tip-off may support a "pregame" record
    after_tip = sorted(t for t in used_times if snaps.parse_time(t) >= tip)
    now = clock()
    audit = {"sources_used": len(used_times), "latest_source_utc": max(used_times), "retrieved_at_or_after_tipoff": after_tip,
             "all_sources_before_tipoff": not after_tip, "executed_at_utc": snaps.iso(now)}
    if not replay and after_tip:
        return stop("source_after_tipoff_refused", audit=audit)

    if not res.record["final_validation"]["ok"]:
        return stop("temp_integrity_failed", validation=res.record["final_validation"])
    whx = inf.load_warehouse(res.temp_path, manifest, specs)
    histx = pi.build_history(whx["verdicts"], whx["unknown"], whx["home"], whx["opponent"], whx["rows"], whx["espn_to_wh"])
    runtime = {**pi.runtime_info(inf.git_sha()), "warehouse_sha256": whx["sha256"],
               "topup": {"base_warehouse_sha256": base_sha, "temp_warehouse_sha256": res.record["temp_warehouse_sha256"],
                         "topup_record_sha256": res.record["record_sha256"]}}
    try:
        topup_times = {f"topup:{g}.{k}": (x or {}).get("retrieved_at") for g, src in sorted(res.record["sources"].items())
                       for k, x in sorted(src.items())}
        prov = None
        if release is not None:
            if wt.sha256_file(release.path) != release.manifest["sqlite_sha256"]:
                return stop("warehouse_release_changed", release=release.tag)
            prov = pi.warehouse_provenance(release.reference(), res.record, whx["sha256"], window_pin or {})
            ledger.log("warehouse_release", tag=release.tag, provenance_sha=prov["provenance_sha256"],
                       available_at=release.publication["available_at_utc"])
        rec = pi.predict_game(snap, models, histx, schedules, now, frozen_info, runtime, replay=replay, provenance=audit,
                              clock=clock, extra_source_times=topup_times, warehouse_release=prov)
    except pi.InferenceRefused as exc:
        return stop("inference_refused", reason=str(exc))
    threshold_block = None
    if thresholds is not None:
        try:
            block = thresholds(rec, histx, rec["timing"]["inference_completed_at_utc"])
            if block is not None:
                rec = tx.attach_to_record(rec, block)
                threshold_block = {"block_sha256": block["block_sha256"], "rows": block["counts"]["rows"],
                                   "abstentions": block["counts"]["abstentions"],
                                   "public_serving_eligible": block["counts"]["public_serving_eligible"],
                                   "dry_run": block["dry_run"]}
        except (tx.Retrospective, tx.FreezeViolation, tx.Ineligible, tx.AmbiguousPrediction) as exc:
            # No partial issuance: a refused block means no record at all for this snapshot.
            return stop("threshold_issuance_refused", reason=f"{type(exc).__name__}: {exc}")
    report = availability(rec)
    target_root = Path(store_root) / ("replays" if replay else "")
    try:
        path = pi.write_record(target_root, rec)
        rel = str(path.relative_to(store_root))
    except pi.DuplicateRecord:
        return stop("duplicate_prediction_skipped", snapshot_sha=snap["snapshot_sha256"])
    except OSError as exc:
        return stop("storage_failure", error=str(exc))
    op = {**out, "status": "ok", "game": g, "snapshot_sha256": snap["snapshot_sha256"],
          "prediction_record": rel, "prediction_record_sha256": rec["record_sha256"], "provenance": rec["provenance"],
          "schema_version": rec["schema_version"], "threshold_probabilities": threshold_block,
          "base_warehouse_sha256": base_sha, "temp_warehouse_sha256": res.record["temp_warehouse_sha256"],
          "topup_record": res.record, "freshness": rec["freshness"], "counts": counts(report), "players": report,
          "prediction_values_sha256": hashlib.sha256(json.dumps([p.get("predictions") for p in rec["players"]],
                                                                sort_keys=True).encode()).hexdigest(),
          "seconds": round(time.time() - t0, 1)}
    try:
        _write_once(Path(store_root) / "ops" / f"{Path(rel).stem}-{g['game_id']}.json", op)
    except OSError as exc:
        return stop("storage_failure", error=f"ops record: {exc}", prediction_record=rel)
    ledger.log("pipeline_done", record=rel, counts=op["counts"], authentic_pregame=rec["provenance"]["authentic_pregame"])
    return op


# --------------------------------------------------------------------------- release-based run (B4.3)


def t90_pin(store_root: Path, snap: Dict[str, Any]) -> Dict[str, Any]:
    """For T−30: the base release tag of this game's T−90 record. A T−90 record that exists but cannot be
    read or verified, or that carries no verified release, fails closed; no T−90 record means none to reuse."""
    window, gid = snap.get("window"), snap["game"]["game_id"]
    if window != "T-30":
        return {"window": window, "pinned_release_tag": None, "reason": "primary_window_selects_newest"}
    recs = sorted((Path(store_root) / "predictions" / gid / "T-90").glob("*.json"))
    if not recs:
        return {"window": window, "pinned_release_tag": None, "reason": "no_t90_record"}
    tags = set()
    for f in recs:
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError) as exc:
            raise wr.ReleaseRefused("t90_record_unreadable", f.name, halt=True) from exc
        # v6 is v5 plus a threshold_probabilities block; the release chain it pins is identical.
        if not pi.verify_record(r) or r.get("schema_version") not in (pi.RECORD_SCHEMA,
                                                                     pi.THRESHOLD_RECORD_SCHEMA):
            raise wr.ReleaseRefused("t90_record_not_verified_v5", f.name, halt=True)
        tags.add(r["warehouse_release"]["base"]["release_tag"])
    if len(tags) != 1:
        raise wr.ReleaseRefused("t90_release_ambiguous", ",".join(sorted(tags)), halt=True)
    tag = tags.pop()
    return {"window": window, "pinned_release_tag": tag, "reason": "reuses_t90_base_release",
            "t90_records": [f.name for f in recs]}


def run_pipeline_release(snapshot: Path, store_root: Path, resolver: wr.Resolver, work: Path, sources: Sources, *,
                         clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc), **kw) -> Dict[str, Any]:
    """The prospective entry point: resolve the immutable base release (T−30 pinned to T−90), then run.

    Any ReleaseRefused stops before inference: no fallback to warehouse-latest, a local file or an
    older release. The release cache file is read-only and only ever copied by the top-up.
    """
    base_out = {"version": VERSION, "label": "RESEARCH_ONLY", "status": None}
    try:
        snap = json.loads(Path(snapshot).read_text())
        if not snaps.verify(snap):
            return {**base_out, "status": "snapshot_invalid"}
        tip = snaps.parse_time(snap["game"]["scheduled_tipoff_utc"])
        pin = t90_pin(store_root, snap)
        release = resolver.resolve_prospective(tip, pinned_tag=pin["pinned_release_tag"])
    except (OSError, ValueError) as exc:
        return {**base_out, "status": "snapshot_unreadable", "error": str(exc)}
    except wr.ReleaseRefused as exc:
        return {**base_out, "status": "warehouse_release_refused", "reason": exc.reason, "detail": exc.detail,
                "halt": exc.halt}
    return {**run_pipeline(snapshot, store_root, release.path, work, sources,
                           expected_base_sha=release.manifest["sqlite_sha256"], clock=clock, release=release,
                           window_pin=pin, **kw), "warehouse_release_tag": release.tag}


# --------------------------------------------------------------------------- release CLI (8D.3B task 2)

#: Exit codes for a workflow: 0 record written; 2 usage (argparse); 3 refused, nothing written;
#: 4 duplicate (the window already has its record; nothing written); 5 HALT (possible tampering).
EXIT_OK, EXIT_REFUSED, EXIT_DUPLICATE, EXIT_HALT = 0, 3, 4, 5
HALT_STATUSES = {"warehouse_release_changed", "warehouse_release_base_mismatch", "warehouse_sha_mismatch"}
SUMMARY_KEYS = ("status", "mode", "reason", "detail", "halt", "error", "warehouse_release_tag", "game", "counts",
                "provenance", "prediction_record", "prediction_record_sha256", "base_warehouse_sha256",
                "temp_warehouse_sha256", "prediction_values_sha256", "seconds")


def exit_code(r: Dict[str, Any]) -> int:
    if r.get("status") == "ok":
        return EXIT_OK
    if r.get("halt") or r.get("status") in HALT_STATUSES:
        return EXIT_HALT
    if r.get("status") == "duplicate_prediction_skipped":
        return EXIT_DUPLICATE
    return EXIT_REFUSED


def snapshot_matches(snapshot: Path, game_id: str, tipoff: str, window: str) -> Optional[str]:
    """The requested game, tip-off and window must be exactly the verified snapshot's (no silent substitution)."""
    try:
        snap = json.loads(Path(snapshot).read_text())
    except (OSError, ValueError) as exc:
        return f"snapshot_unreadable: {exc}"
    if not snaps.verify(snap):
        return "snapshot_invalid"
    g = snap.get("game") or {}
    try:
        same_tip = snaps.parse_time(g["scheduled_tipoff_utc"]) == snaps.parse_time(tipoff)
    except (KeyError, ValueError, TypeError):
        return "tipoff_unparseable"
    mismatches = [k for k, ok in (("game_id", str(g.get("game_id")) == game_id), ("tipoff", same_tip),
                                  ("window", snap.get("window") == window)) if not ok]
    return "snapshot_mismatch:" + ",".join(mismatches) if mismatches else None


def release_main(argv: Optional[Sequence[str]] = None, *, transport: Optional[wr.Transport] = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc), **pipeline_kw) -> int:
    """Prospective inference on a dated immutable release: a thin wrapper over `run_pipeline_release`.

    Resolution, verification, top-up, frozen inference and the write-once record are all the existing
    functions; this only parses arguments, checks the request against the snapshot, builds the
    read-only GitHub transport and turns the result into one JSON summary and an exit code.
    `transport`/`clock`/`pipeline_kw` are test seams (synthetic fixtures); production passes none.
    """
    p = argparse.ArgumentParser(prog="research_pregame_pipeline release",
                                description="Pregame inference on a dated immutable warehouse release (RESEARCH_ONLY).")
    p.add_argument("--snapshot", type=Path, required=True, help="verified pregame snapshot (pregame-snapshot-2)")
    p.add_argument("--fixtures", type=Path, required=True, help="sources recorded pregame by `capture`")
    p.add_argument("--store", type=Path, required=True, help="append-only record store")
    p.add_argument("--work", type=Path, required=True, help="scratch directory for the top-up copy")
    p.add_argument("--cache", type=Path, required=True, help="content-addressed release cache")
    p.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), help="OWNER/NAME (default $GITHUB_REPOSITORY)")
    p.add_argument("--game-id", required=True)
    p.add_argument("--tipoff", required=True, help="scheduled tip-off, ISO 8601 with offset")
    p.add_argument("--window", required=True, choices=("T-90", "T-30"))
    p.add_argument("--github-output", type=Path, default=os.environ.get("GITHUB_OUTPUT") or None,
                   help="append status/exit_code/record lines here (default $GITHUB_OUTPUT)")
    a = p.parse_args(argv)
    if not a.repo and transport is None:
        p.error("--repo is required (or set GITHUB_REPOSITORY)")
    try:
        t = transport or wr.GitHubTransport(a.repo)
    except ValueError as exc:
        p.error(str(exc))
    for d in (a.fixtures, a.store, a.work, a.cache):
        collector.check_store(d)

    problem = snapshot_matches(a.snapshot, a.game_id, a.tipoff, a.window)
    if problem:
        r: Dict[str, Any] = {"version": VERSION, "label": "RESEARCH_ONLY", "status": "request_refused", "reason": problem}
    else:
        resolver = wr.Resolver(t, a.cache, clock=clock)            # require_immutable stays True
        r = run_pipeline_release(a.snapshot, a.store, resolver, a.work, fixture_sources(a.fixtures),
                                 clock=clock, **pipeline_kw)
    code = exit_code(r)
    summary = {k: r.get(k) for k in SUMMARY_KEYS if r.get(k) is not None}
    summary["exit_code"] = code
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    if a.github_output:
        with open(a.github_output, "a") as f:
            f.write(f"status={r.get('status')}\nexit_code={code}\nrecord={r.get('prediction_record') or ''}\n")
    return code


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["release"]:
        return release_main(argv[1:])
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("capture", "run"))
    p.add_argument("--snapshot", type=Path, required=True)
    p.add_argument("--base", type=Path, required=True)
    p.add_argument("--fixtures", type=Path, required=True)
    p.add_argument("--store", type=Path)
    p.add_argument("--work", type=Path)
    p.add_argument("--replay", action="store_true")
    p.add_argument("--expected-base-sha", default=rt.VERIFIED_RESEARCH_WAREHOUSE)
    a = p.parse_args(argv)
    for d in (a.fixtures, a.store, a.work):
        if d is not None:
            collector.check_store(d)
    if a.mode == "capture":
        print(json.dumps(capture(a.snapshot, a.base, a.fixtures), indent=2))
        return 0
    r = run_pipeline(a.snapshot, a.store, a.base, a.work, fixture_sources(a.fixtures),
                     expected_base_sha=a.expected_base_sha, replay=a.replay)
    print(json.dumps({k: r.get(k) for k in ("status", "mode", "game", "counts", "provenance", "prediction_record",
                                             "base_warehouse_sha256", "temp_warehouse_sha256", "freshness",
                                             "prediction_values_sha256", "seconds", "reason", "error")
                      if r.get(k) is not None}, indent=2, default=str))
    if r.get("topup_record"):
        print(json.dumps({"added": r["topup_record"]["added_games"], "quarantined": r["topup_record"]["quarantined"]}, default=str))
    return 0 if r["status"] == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
