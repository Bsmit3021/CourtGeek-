"""Step 8D.0: prediction-pipeline readiness. RESEARCH_ONLY; the test split is not read.

    .venv/bin/python -m backend.scripts.research_player_pipeline_readiness --read-only PATH --out DIR

Reads the warehouse immutable and query-only and refuses one that fails any
integrity check. Loads the frozen Step 8B/8C artifacts without refitting
anything, refuses to continue unless each reproduces its own stored
validation predictions and every step froze the same test keys, then writes
to DIR only:

  warehouse.json            input SHA-256, integrity result, as-of limitation
  sources.json              pregame source inventory and point-in-time audit
  artifacts.json            every upstream file's SHA-256, cross-step consistency
  reproduction.json         reloaded models vs their stored validation predictions
  candidates.json           candidate reconciliation (train, validation)
  compatibility.json        joint participation/conditional population
  dry_run.json              validation-only unconditional pipeline vs 8B
  missing_inputs.json       NaN share per model input on the joint population
  protocol.json             the Step 8D evaluation protocol and GO/NO-GO criteria
  readiness.json            gate results and the readiness verdict
  REPORT.md, artifact_hashes.json

The test split's keys are digested (to prove they are unchanged) and nothing
else about it is touched: no features, predictions or labels.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_player_baselines as base  # noqa: E402
from backend.services.data import opponent_features as of  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.services.research import player_pipeline_readiness as pr  # noqa: E402
from backend.services.research import player_stats_lgbm as ps  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

RESEARCH = ROOT / "backend/data/research"
DEFAULT_DIRS = {"8b": RESEARCH / "player_baselines/step8b-8d54345b",
                "8c1": RESEARCH / "player_minutes_lgbm/step8c1-8d54345b",
                "8c2": RESEARCH / "player_stats_lgbm/step8c2-8d54345b",
                "8c3": RESEARCH / "player_participation_lgbm/step8c3-8d54345b"}
#: Files that hold validation predictions only. 8B's predictions.csv.gz also holds test rows and is never read.
STORED = {"8c1": "predictions_validation.csv.gz", "8c2": "predictions_validation.csv.gz",
          "8c3": "predictions_validation.csv.gz"}
NOT_READ = {"8b/predictions.csv.gz": "holds 8B test-split predictions and labels (8B scored its selected "
                                     "baselines once); never opened here",
            "8b/test_keys.json.gz": "frozen test keys; digests are compared via split manifests instead"}
CI = ROOT / ".github/workflows/ci.yml"
INJURY_LOG = ROOT / "backend/data/history/injury_log.json"
ROSTER_INDEX = ROOT / "backend/data/courtgeek/roster_index.json"
REPORT_REVISION = 1


def canonical(doc: Any) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n"


def rel(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


# --------------------------------------------------------------------------- inputs


def load_extra(path: Path, config: pb.Config):
    """Opponent context, earlier DNP reasons and provenance: pre-test rows only."""
    end = config.validation_end
    warehouse = v.open_read_only(path)
    conn = warehouse.conn
    try:
        opponent = of.load(conn)
        reasons = {(str(r[0]), str(r[1])): r[2] for r in conn.execute(
            "SELECT game_id, athlete_id, dnp_reason FROM courtgeek_player_games "
            "WHERE provider = 'espn' AND did_not_play = 1 AND date_utc < ?", (end,))}
        prov = conn.execute(
            "SELECT COUNT(*), MIN(fetched_at), MAX(fetched_at), MIN(observed_at), MAX(observed_at), "
            "SUM(julianday(fetched_at) - julianday(date_utc) < 1) FROM courtgeek_player_games "
            "WHERE provider = 'espn' AND date_utc < ?", (end,)).fetchone()
        games = conn.execute("SELECT COUNT(*), MIN(fetched_at), MAX(fetched_at) FROM games WHERE date_utc < ?",
                             (end,)).fetchone()
        sched = conn.execute("SELECT COUNT(*), MIN(date_utc), MAX(date_utc), MIN(fetched_at), MAX(fetched_at) "
                             "FROM scheduled_games").fetchone()
        corrections = conn.execute("SELECT COUNT(*) FROM courtgeek_player_game_corrections WHERE date_utc < ?",
                                   (end,)).fetchone()[0]
        tables = sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"))
    finally:
        conn.close()
    provenance = {
        "player_rows_pre_test": {"rows": prov[0], "fetched_at": [prov[1], prov[2]], "observed_at": [prov[3], prov[4]],
                                 "fetched_within_1_day_of_tipoff": prov[5]},
        "games_pre_test": {"rows": games[0], "fetched_at": [games[1], games[2]]},
        "scheduled_games": {"rows": sched[0], "date_utc": [sched[1], sched[2]], "fetched_at": [sched[3], sched[4]]},
        "corrections_pre_test": corrections, "tables": tables,
    }
    return opponent, reasons, provenance


def sources(provenance: Dict[str, Any], config: pb.Config) -> Dict[str, Any]:
    injury = json.loads(INJURY_LOG.read_text()) if INJURY_LOG.exists() else None
    roster = json.loads(ROSTER_INDEX.read_text()) if ROSTER_INDEX.exists() else None
    tables = set(provenance["tables"])
    return {
        "label": pr.LABEL,
        "warehouse_roster_injury_lineup_tables": sorted(t for t in tables if any(
            k in t for k in ("roster", "injur", "lineup", "inactive", "transaction"))) or "none",
        "injury_log": None if injury is None else {
            "path": rel(INJURY_LOG), "kind": "append-only transition log of ESPN's daily injury report",
            "first_observed": injury["first_observed"], "last_observed": injury["last_observed"],
            "rows": injury["n_rows"], "identity": "player display name and team name only (no athlete_id)",
            "timestamp": "observed_at = when the pipeline first saw a change (daily run), not when it happened",
            "covers_train_or_validation": injury["first_observed"] < config.validation_end},
        "roster_index": None if roster is None else {
            "path": rel(ROSTER_INDEX), "kind": "single current snapshot of 30 ESPN team rosters",
            "retrieved_at": roster["retrieved_at"], "season": roster["season"], "players": roster["player_count"],
            "identity": "ESPN athlete_id", "history": "none: unchanged snapshots are not rewritten",
            "covers_train_or_validation": roster["retrieved_at"] < config.validation_end},
        "box_score_dnp_reason": "stored per DNP row; usable pregame only for EARLIER games",
        "scheduled_games": provenance["scheduled_games"],
        "point_in_time": {
            **{k: provenance[k] for k in ("player_rows_pre_test", "games_pre_test", "corrections_pre_test")},
            "finding": "every pre-test player row and game row was fetched after the fact (backfill); no "
                       "historical row is a point-in-time capture, so values may include later corrections",
        },
    }


def read_stored(path: Path) -> Dict[str, Dict[str, Any]]:
    import csv
    import gzip
    out = {}
    with gzip.open(path, "rt") as f:
        for row in csv.DictReader(f):
            if row["split"] != "validation":
                raise SystemExit(f"{rel(path)} holds a non-validation row; refusing to read it")
            key = row["key"] if "target" not in row else f"{row['target']}|{row['key']}"
            out[key] = {k: float(x) for k, x in row.items() if x not in ("", None) and k not in
                        ("split", "key", "start", "target")}
    return out


# --------------------------------------------------------------------------- checks


def artifacts(dirs: Dict[str, Path], sha: str, data) -> Dict[str, Any]:
    files = {}
    for step, d in dirs.items():
        for p in sorted(d.rglob("*")):
            if p.is_file():
                name = f"{step}/{p.relative_to(d)}"
                files[name] = {"bytes": p.stat().st_size, "sha256": None if name in NOT_READ else pr.sha256_file(p)}
    manifests = {s: json.loads((d / "split_manifest.json").read_text()) for s, d in dirs.items()}
    digest = lambda s, t: (manifests[s]["test_keys_sha256"][t] if isinstance(manifests[s]["test_keys_sha256"], dict)
                           else manifests[s]["test_keys_sha256"])
    current = {t: pb.keys_digest(data[t]["test"]) for t in ("participation", *pr.STATS)}
    checks = {
        "warehouse_sha_matches": {s: m["warehouse_sqlite_sha256"] == sha for s, m in manifests.items()},
        "test_digest_participation": {"8b": digest("8b", "participation"), "8c3": digest("8c3", "participation"),
                                      "now": current["participation"]},
        "test_digest_value": {"8b": {t: digest("8b", t) for t in pr.STATS}, "8c1": digest("8c1", "minutes"),
                              "8c2": {t: digest("8c2", t) for t in pr.STATS}, "now": {t: current[t] for t in pr.STATS}},
        "test_evaluated_flags": {s: m.get("test_evaluated") for s, m in manifests.items()},
        "step8b_test_metrics_exist": "test_selected_only" in json.loads((dirs["8b"] / "metrics.json").read_text()),
    }
    p_ok = len({checks["test_digest_participation"][k] for k in ("8b", "8c3", "now")}) == 1
    v_ok = all(len({checks["test_digest_value"]["8b"][t], checks["test_digest_value"]["8c2"][t],
                    checks["test_digest_value"]["now"][t]}) == 1 for t in pr.STATS) and \
        checks["test_digest_value"]["8c1"] == current["minutes"]
    checks["test_keys_unchanged"] = p_ok and v_ok
    return {"label": pr.LABEL, "files": files, "not_read": NOT_READ, "checks": checks}


def reproduction(models: pr.Models, dirs, data, opponent, config: pb.Config) -> Dict[str, Any]:
    stored = {s: read_stored(dirs[s] / f) for s, f in STORED.items()}
    out: Dict[str, Any] = {"tolerance": pr.REPRODUCE_TOLERANCE}
    prow = data["participation"]["validation"]
    out["8c3_lightgbm_none"] = pr.reproduce(stored["8c3"], prow, pr.participation_lgbm(models, prow), "lightgbm_none")
    out["8b_logistic"] = pr.reproduce(stored["8c3"], prow, pr.participation_8b(models, prow, config), "logistic")
    mrow = data["minutes"]["validation"]
    out["8c1_lightgbm"] = pr.reproduce(stored["8c1"], mrow, models.minutes.predict(mrow), "lightgbm")
    out["8b_minutes_l5"] = pr.reproduce(stored["8c1"], mrow, pr.conditional_8b("minutes", mrow), "minutes_l5")
    for s in ps.TARGETS:
        rows = data[s]["validation"]
        extras = pr.extras_for(models, rows, opponent)
        keyed = {k.split("|", 1)[1]: x for k, x in stored["8c2"].items() if k.startswith(f"{s}|")}
        out[f"8c2_{s}_{pr.STAT_VARIANT}"] = pr.reproduce(keyed, rows, models.stats[s].predict(rows, extras),
                                                         f"lightgbm_{pr.STAT_VARIANT}")
        out[f"8b_{pr.BASELINE_8B[s]}"] = pr.reproduce(keyed, rows, pr.conditional_8b(s, rows), pr.BASELINE_8B[s])
    out["all_ok"] = all(x["ok"] for x in out.values() if isinstance(x, dict))
    return out


def ci_lists(name: str) -> bool:
    text = CI.read_text()
    research = text.split("research:", 1)[1].split("\n  frontend:", 1)[0]
    return name in research and "COURTGEEK_REQUIRE_LIGHTGBM: '1'" in research


def verdict(art, repro, compat, protocol_sha: str) -> Dict[str, Any]:
    gates = {
        "integrity_checks_pass": True,
        "warehouse_sha_matches_all_steps": all(art["checks"]["warehouse_sha_matches"].values()),
        "test_keys_unchanged_across_steps": art["checks"]["test_keys_unchanged"],
        "no_lightgbm_step_evaluated_test": not any(art["checks"]["test_evaluated_flags"].get(s) for s in ("8c1", "8c2", "8c3")),
        "frozen_models_reproduce_validation": repro["all_ok"],
        "conditional_population_is_joint_played": all(
            s["conditional_population_is_joint_played"] for s in compat["stats"].values()),
        "ci_research_job_requires_participation_tests": ci_lists("test_player_participation_lgbm.py"),
        "protocol_frozen": bool(protocol_sha),
    }
    return {"label": pr.LABEL, "gates": gates, "all_gates_pass": all(gates.values()), "protocol_sha256": protocol_sha,
            "scope": "independent evaluation of the box-score-conditional pipeline (as in 8B/8C). Not a "
                     "pregame-roster deployment: no roster/injury snapshot exists for the test dates."}


# --------------------------------------------------------------------------- run


def run(path: Path, out: Path, manifest: Dict[str, Any], specs, dirs: Dict[str, Path] = DEFAULT_DIRS,
        config: pb.Config = pb.Config(), reps: int = 2000, seed: int = 8031) -> Dict[str, Any]:
    lib = pm.require_lightgbm()
    items, integrity = base.load(path, manifest, specs)
    if integrity["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {integrity['failures']}")
    sha = report.file_sha256(path)
    opponent, reasons, provenance = load_extra(path, config)
    parts = pb.split(items, config)
    data = pb.datasets(parts)
    art = artifacts(dirs, sha, data)
    if not art["checks"]["test_keys_unchanged"]:
        raise SystemExit("the frozen test keys differ from the upstream steps")
    data = {t: {k: rows for k, rows in d.items() if k != "test"} for t, d in data.items()}   # test dropped here
    every = pr.pre_test(items, config)
    del items, parts

    out.mkdir(parents=True, exist_ok=True)
    docs: Dict[str, Any] = {}
    docs["warehouse.json"] = {"label": pr.LABEL, "sqlite_sha256": sha, "integrity": integrity,
                              "as_of_limitation": base.AS_OF_LIMITATION}
    docs["sources.json"] = sources(provenance, config)
    docs["artifacts.json"] = art

    models = pr.load_models(dirs)
    repro = reproduction(models, dirs, data, opponent, config)
    docs["reproduction.json"] = {"label": pr.LABEL, "model_files": models.hashes, **repro}
    if not repro["all_ok"]:
        for name, doc in docs.items():
            (out / name).write_text(canonical(doc))
        raise SystemExit(f"frozen artifacts do not reproduce their validation predictions: {repro}")

    docs["candidates.json"] = pr.reconcile_candidates(
        every, {n: data["participation"][n] for n in ("train", "validation")}, reasons, config)
    prow = data["participation"]["validation"]
    joint = pr.joint_population(prow)
    compat = pr.compatibility(prow, {s: data[s]["validation"] for s in pr.STATS}, joint)
    compat["train"] = pr.compatibility(data["participation"]["train"], {s: data[s]["train"] for s in pr.STATS},
                                       pr.joint_population(data["participation"]["train"]))
    compat["train"].pop("train", None)
    docs["compatibility.json"] = {"label": pr.LABEL, **compat}
    candidate, _ = pp.population_audit(every)
    starts = pb.season_starts(every)
    docs["dry_run.json"] = pr.dry_run(models, prow, joint, opponent, candidate, config, starts, reps, seed)
    docs["missing_inputs.json"] = {"label": pr.LABEL, **pr.missing_inputs(
        models, joint["ready"], pr.extras_for(models, joint["ready"], opponent))}
    digests = {"participation": art["checks"]["test_digest_participation"]["now"],
               **{t: d for t, d in art["checks"]["test_digest_value"]["now"].items()}}
    docs["protocol.json"] = pr.protocol(models.hashes, digests)
    protocol_sha = pm.sha256_text(canonical(docs["protocol.json"]))
    docs["readiness.json"] = verdict(art, repro, compat, protocol_sha)
    docs["config.json"] = {"label": pr.LABEL, "version": pr.VERSION, "lightgbm": lib.__version__,
                           "baseline_config": config.__dict__, "bootstrap_reps": reps, "seed": seed,
                           "upstream": {k: rel(d) for k, d in dirs.items()}}

    hashes = {}
    for name, doc in docs.items():
        text = canonical(doc)
        (out / name).write_text(text)
        hashes[name] = pm.sha256_text(text)
    text = markdown(docs, hashes)
    (out / "REPORT.md").write_text(text)
    hashes["REPORT.md"] = pm.sha256_text(text)
    (out / "artifact_hashes.json").write_text(canonical({"label": pr.LABEL, "sha256": hashes}))
    return docs


# --------------------------------------------------------------------------- report


def _ci(b: Dict[str, Any], m: str, d: int = 4) -> str:
    lo, hi = b[f"{m}_difference_ci95"]
    return f"{b[f'{m}_difference']:+.{d}f} [{lo:+.{d}f}, {hi:+.{d}f}]"


def markdown(docs: Dict[str, Any], hashes: Dict[str, str]) -> str:
    c, comp, dr, r = docs["candidates.json"], docs["compatibility.json"], docs["dry_run.json"], docs["readiness.json"]
    src = docs["sources.json"]
    L = [f"# Step 8D.0 prediction-pipeline readiness — {pr.LABEL}, provisional\n",
         f"- Warehouse SQLite `{docs['warehouse.json']['sqlite_sha256']}`",
         f"- Protocol `{r['protocol_sha256']}` (protocol.json, frozen before any test scoring)",
         "- Test split: keys digested only; no features, predictions or labels read\n",
         "## Gates\n", "| Gate | Pass |", "|---|---|"]
    L += [f"| {k} | {'yes' if v else '**NO**'} |" for k, v in r["gates"].items()]
    L += [f"\nAll gates pass: **{r['all_gates_pass']}**. Scope: {r['scope']}\n",
          "## Pregame sources\n",
          f"- Warehouse roster/injury/lineup tables: {src['warehouse_roster_injury_lineup_tables']}",
          f"- Injury log: first observed {src['injury_log']['first_observed']} (covers train/validation: "
          f"{src['injury_log']['covers_train_or_validation']}); names only, no athlete ids",
          f"- Roster index: one snapshot {src['roster_index']['retrieved_at']} (season {src['roster_index']['season']})",
          f"- Point in time: {src['point_in_time']['finding']}\n",
          "## Candidate reconciliation (rule from earlier box scores)\n",
          "| Split | Labelled rows | Rule recall | Missed | Absent candidates (availability unknown) |",
          "|---|---|---|---|---|"]
    for s in ("train", "validation"):
        x = c[s]
        L.append(f"| {s} | {x['labelled_rows']:,} | {x['recall']:.4f} | {x['missed']['total']:,} | "
                 f"{x['absent_candidates']['total']:,} |")
    for s in ("train", "validation"):
        x = c[s]
        L += [f"\n**{s}** — missed rows by pregame reason: " +
              ", ".join(f"{k} {n:,}" for k, n in x["missed"]["by_reason"].items()),
              f"\n**{s}** — absent candidates by retrospective category: " +
              ", ".join(f"{k} {n:,}" for k, n in x["absent_candidates"]["by_retrospective_category"].items()),
              f"\n**{s}** — absent candidates by last pregame status: " +
              ", ".join(f"{k} {n:,}" for k, n in x["absent_candidates"]["by_last_pregame_status"].items())]
    L += ["\n## Joint population (validation)\n",
          f"Participation rows {comp['participation_rows']:,}; with a full valid L10 window "
          f"{comp['ready_full_l10_window']:,}; without: {comp['not_ready_by_window_reason']}\n",
          "| Stat | Joint rows | Played | DNP | Conditional pop = joint played |", "|---|---|---|---|---|"]
    for s, x in comp["stats"].items():
        L.append(f"| {s} | {x['joint_rows']:,} | {x['played']:,} | {x['dnp']:,} | "
                 f"{x['conditional_population_is_joint_played']} |")
    for s, x in comp["stats"].items():
        L.append(f"\n{s}: {x['ready_excluded']:,} ready rows excluded ({x['ready_excluded_dnp']:,} of them DNP) by "
                 f"{x['ready_excluded_by_reason']}")
    pj = dr["participation_on_joint_population"]
    L += ["\n## Validation dry run (no test data)\n",
          f"P(play) on the joint population (n={pj['n']:,}): LightGBM log loss {pj['lightgbm']['log_loss']:.5f}, "
          f"ECE {pj['lightgbm']['calibration']['ece']:.4f}; 8B logistic {pj['step8b_logistic']['log_loss']:.5f}, "
          f"ECE {pj['step8b_logistic']['calibration']['ece']:.4f}; difference "
          f"{_ci(pj['lightgbm_vs_step8b'], 'log_loss', 5)}\n",
          "| Stat | Uncond. RMSE LightGBM | Uncond. RMSE 8B | ΔRMSE [95% CI] | ΔMAE [95% CI] | Cond. ΔRMSE [95% CI] |",
          "|---|---|---|---|---|---|"]
    for s, x in dr["stats"].items():
        u, b = x["unconditional"], x["unconditional_lightgbm_vs_step8b"]
        L.append(f"| {s} | {u['lightgbm_pipeline']['rmse']:.4f} | {u['step8b_pipeline']['rmse']:.4f} | "
                 f"{_ci(b, 'rmse')} | {_ci(b, 'mae')} | {_ci(x['conditional']['lightgbm_vs_step8b'], 'rmse')} |")
    p = docs["protocol.json"]
    L += [f"\n## Step 8D protocol (`{p['version']}`, {p['status']})\n", p["scope"] + "\n",
          "**Pre-scoring gates** (the test split is not read unless all hold):\n"]
    L += [f"- {g}" for g in p["pre_scoring_gates"]]
    L += ["\n**Primary endpoints**: " + "; ".join(p["decision"]["primary_endpoints"]) +
          f". Uncertainty: {p['uncertainty']['method']}, {p['uncertainty']['reps']} reps, seed "
          f"{p['uncertainty']['seed']}, {p['uncertainty']['interval']} interval.\n",
          f"**Decision mechanics**: {p['decision']['difference']}. Interval: {p['decision']['interval']}. "
          + "; ".join(f"{k}: {v}" for k, v in p["decision"]["endpoint_states"].items())
          + f". {p['decision']['thresholds_use']}. Order: {p['decision']['order']}.\n",
          "**GO** requires all of:\n"]
    L += [f"- {g}" for g in p["decision"]["GO"]]
    L += ["\n**NO-GO** if any of:\n"] + [f"- {g}" for g in p["decision"]["NO_GO"]]
    x = p["prior_test_exposure"]
    L += [f"\n**Prior test exposure**: {x['step8b']} Accidental exposures in Step 8D.0: "
          + "; ".join(x["accidental_exposures_step8d0"]) + f". {x['lightgbm_models']}. "
          f"Nature: {x['nature_of_evaluation']}.\n"]
    L += [f"\n**INCONCLUSIVE**: {p['decision']['INCONCLUSIVE']}\n", "**Rules**:\n"] + [f"- {g}" for g in p["rules"]]
    L += ["\n## Files\n", "| File | SHA-256 |", "|---|---|"]
    L += [f"| {k} | `{v}` |" for k, v in sorted(hashes.items())]
    return "\n".join(L) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    args = p.parse_args(argv)
    docs = run(args.read_only, args.out, json.loads(args.manifest.read_text()), pe.load_correction_specs())
    print(json.dumps(docs["readiness.json"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
