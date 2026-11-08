"""Step 8D.1: one-shot frozen-test evaluation (protocol step8d-protocol-2). RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_player_pipeline_evaluation --read-only PATH --out DIR \
        --approved-protocol-sha256 HEX --ci-evidence TEXT

Refuses an existing DIR: the evaluation runs once. Every pre-scoring gate is
checked before the test split is scored; if one fails, gates.json is written
and the run stops without computing a single test metric. No test
predictions are written.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_player_baselines as base  # noqa: E402
from backend.scripts import research_player_pipeline_readiness as rs  # noqa: E402
from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
from backend.services.research import player_minutes_lgbm as pm  # noqa: E402
from backend.services.research import player_participation_lgbm as pp  # noqa: E402
from backend.services.research import player_pipeline_evaluation as pv  # noqa: E402
from backend.services.research import player_pipeline_readiness as pr  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

READINESS = ROOT / "backend/data/research/player_pipeline/step8d0-8d54345b"
DISCLOSURE = ("Not a perfectly blind holdout. Step 8B previously computed test metrics once for its selected "
              "baselines and stored their test predictions. In Step 8D.0 two test results were accidentally "
              "seen: one 8B test row (label and logistic probability) and the 8B rebounds baseline test MAE "
              "(about 1.96). No 8C LightGBM model was scored, tuned or selected on the test split before this "
              "run. This is a prespecified, one-shot challenger comparison of frozen models.")
SCOPE = ("Historical, box-score-conditional evaluation: rows are players listed in each test box score (as in "
         "8B/8C), on backfilled data. It does not measure live pregame readiness: no roster, injury or inactive "
         "snapshot exists for the test dates, and absent pregame candidates are not scored.")


def git_clean(path: Path) -> bool:
    r = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", str(path)], cwd=ROOT)
    t = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)], cwd=ROOT, capture_output=True)
    return r.returncode == 0 and t.returncode == 0


def gate_failure(out: Path, gates: Dict[str, Any]) -> None:
    out.mkdir(parents=True)
    (out / "gates.json").write_text(rs.canonical({"label": pv.LABEL, "gates": gates, "test_scored": False}))
    raise SystemExit(f"pre-scoring gate failed; the test split was not scored: "
                     f"{[k for k, g in gates.items() if not g['pass']]}")


def run(path: Path, out: Path, approved: str, ci_evidence: str, manifest: Dict[str, Any], specs,
        readiness: Path = READINESS, dirs: Dict[str, Path] = rs.DEFAULT_DIRS, config: pb.Config = pb.Config()):
    if out.exists():
        raise SystemExit(f"{out} exists: the frozen-test evaluation runs once")
    lib = pm.require_lightgbm()
    gates: Dict[str, Dict[str, Any]] = {}

    def gate(name, ok, detail=None):
        gates[name] = {"pass": bool(ok), "detail": detail}

    # --- gates that need no warehouse rows
    proto_text = (readiness / "protocol.json").read_text()
    protocol = json.loads(proto_text)
    proto_sha = pm.sha256_text(proto_text)
    gate("protocol_sha256_matches_approved", proto_sha == approved, {"file": proto_sha, "approved": approved})
    gate("protocol_file_committed_unmodified", git_clean(readiness / "protocol.json"))
    gate("protocol_version", protocol.get("version") == pv.PROTOCOL_VERSION, protocol.get("version"))
    gate("ci_research_job_green_on_pushed_commit", bool(ci_evidence), ci_evidence)
    sha = report.file_sha256(path)
    frozen_sha = json.loads((readiness / "warehouse.json").read_text())["sqlite_sha256"]
    gate("warehouse_sha256_matches", sha == frozen_sha, {"now": sha, "frozen": frozen_sha})
    try:
        models = pr.load_models(dirs)
        hashes_ok = models.hashes == protocol["frozen_inputs"]["model_files_sha256"]
        gate("model_and_calibrator_files_match_hashes", hashes_ok, models.hashes)
    except (ValueError, OSError, KeyError) as e:
        gate("model_and_calibrator_files_match_hashes", False, str(e))
    if not all(g["pass"] for g in gates.values()):
        gate_failure(out, gates)

    # --- gates on keys and validation only
    items, integrity = base.load(path, manifest, specs)
    gate("warehouse_integrity_checks", not integrity["failures"], integrity["failures"])
    opponent, reasons, _ = rs.load_extra(path, config)
    parts = pb.split(items, config)
    data = pb.datasets(parts)
    digests = {t: pb.keys_digest(data[t]["test"]) for t in ("participation", *pr.STATS)}
    gate("test_key_digests_match", digests == protocol["frozen_inputs"]["test_keys_sha256"], digests)
    val = {t: {k: r for k, r in d.items() if k != "test"} for t, d in data.items()}
    repro = rs.reproduction(models, dirs, val, opponent, config)
    gate("frozen_models_reproduce_validation", repro["all_ok"],
         {k: x["max_abs_difference"] for k, x in repro.items() if isinstance(x, dict)})
    prow = val["participation"]["validation"]
    compat = pr.compatibility(prow, {s: val[s]["validation"] for s in pr.STATS}, pr.joint_population(prow))
    frozen = json.loads((readiness / "compatibility.json").read_text())
    same = {k: compat[k] == frozen[k] for k in ("participation_rows", "ready_full_l10_window",
                                                  "participation_keys_sha256", "ready_keys_sha256",
                                                  "not_ready_by_window_reason")}
    same["stats"] = compat["stats"] == frozen["stats"]
    gate("validation_populations_and_exclusions_unchanged", all(same.values()), same)
    if not all(g["pass"] for g in gates.values()):
        gate_failure(out, gates)

    # --- evaluation start: test observations are used from here on, once
    out.mkdir(parents=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    (out / "evaluation_start.json").write_text(rs.canonical(
        {"label": pv.LABEL, "started_at": started, "protocol_sha256": proto_sha, "gates": gates}))
    test = data["participation"]["test"]
    joint = pr.joint_population(test)
    tcompat = pr.compatibility(test, {s: data[s]["test"] for s in pr.STATS}, joint)
    conditional_ok = all(x["conditional_population_is_joint_played"] for x in tcompat["stats"].values())
    gate("test_conditional_population_is_joint_played", conditional_ok,
         {s: {k: x[k] for k in ("value_eligible_not_in_joint_played", "joint_played_not_value_eligible")}
          for s, x in tcompat["stats"].items()})
    franchise_test = [i for i in parts["test"] if i.verdict.observation.franchise_game]
    populations = {"label": pv.LABEL, "split": "test", **tcompat,
                   "exclusions": pv.exclusions(franchise_test, test, joint),
                   "test_window": {"first": min(i.sample.start for i in test).isoformat(),
                                   "last": max(i.sample.start for i in test).isoformat(),
                                   "games": len({i.sample.game_id for i in test})}}
    gates_passed = all(g["pass"] for g in gates.values())
    if not gates_passed:
        (out / "gates.json").write_text(rs.canonical({"label": pv.LABEL, "gates": gates, "test_scored": False}))
        raise SystemExit("test conditional population differs from the joint played population; not scored")

    candidate, _ = pp.population_audit(items)
    starts = pb.season_starts(items)
    unc = protocol["uncertainty"]
    results = pv.score(models, test, joint, opponent, candidate, config, starts, unc["reps"], unc["seed"])
    decision = pv.decide(results, gates_passed)

    docs = {
        "manifest.json": {"label": pv.LABEL, "version": pv.VERSION, "protocol_version": protocol["version"],
                          "protocol_sha256": proto_sha, "approved_protocol_sha256": approved,
                          "warehouse_sqlite_sha256": sha, "model_files_sha256": models.hashes,
                          "test_keys_sha256": digests, "lightgbm": lib.__version__, "started_at": started,
                          "bootstrap": unc, "scored_once": True, "test_predictions_written": False,
                          "disclosure": DISCLOSURE, "scope": SCOPE},
        "gates.json": {"label": pv.LABEL, "gates": gates, "test_scored": True},
        "populations.json": populations,
        "metrics.json": {"label": pv.LABEL, **results},
        "decision.json": decision,
    }
    hashes = {}
    for name, doc in docs.items():
        text = rs.canonical(doc)
        (out / name).write_text(text)
        hashes[name] = pm.sha256_text(text)
    hashes["evaluation_start.json"] = report.file_sha256(out / "evaluation_start.json")
    text = markdown(docs)
    (out / "REPORT.md").write_text(text)
    hashes["REPORT.md"] = pm.sha256_text(text)
    (out / "artifact_hashes.json").write_text(rs.canonical({"label": pv.LABEL, "sha256": hashes}))
    return docs


def _ci(b, m, d=4):
    lo, hi = b[f"{m}_difference_ci95"]
    return f"{b[f'{m}_difference']:+.{d}f} [{lo:+.{d}f}, {hi:+.{d}f}]"


def markdown(docs) -> str:
    m, d, pop, man = docs["metrics.json"], docs["decision.json"], docs["populations.json"], docs["manifest.json"]
    p = m["participation"]
    L = [f"# Step 8D.1 one-shot frozen-test evaluation — {pv.LABEL}\n",
         f"**Verdict (mechanical, protocol {man['protocol_version']}): {d['verdict']}**\n",
         f"- Protocol `{man['protocol_sha256']}`; warehouse `{man['warehouse_sqlite_sha256']}`",
         f"- Started {man['started_at']}; scored once; no test predictions written\n",
         f"> {man['disclosure']}\n", f"> {man['scope']}\n",
         f"## Participation (n={p['n']:,})\n", "| Model | Log loss | Brier | ECE | AUC |", "|---|---|---|---|---|"]
    for k in ("lightgbm", "step8b_logistic"):
        x = p[k]
        L.append(f"| {k} | {x['log_loss']:.5f} | {x['brier']:.5f} | {x['calibration']['ece']:.4f} | {x['auc']:.4f} |")
    L.append(f"\nLightGBM − 8B: log loss {_ci(p['lightgbm_vs_step8b'], 'log_loss', 5)}, Brier "
             f"{_ci(p['lightgbm_vs_step8b'], 'brier', 5)}, ECE {_ci(p['lightgbm_vs_step8b'], 'ece')}\n")
    L += ["## Unconditional expectations (P(play) × conditional; DNP = 0)\n",
          "| Stat | n | RMSE LGBM | RMSE 8B | ΔRMSE [95% CI] | ΔMAE [95% CI] | Bias LGBM / 8B | State |",
          "|---|---|---|---|---|---|---|---|"]
    for s, x in m["stats"].items():
        u, b = x["unconditional"], x["unconditional_lightgbm_vs_step8b"]
        L.append(f"| {s} | {x['joint_rows']:,} | {u['lightgbm_pipeline']['rmse']:.4f} | {u['step8b_pipeline']['rmse']:.4f} | "
                 f"{_ci(b, 'rmse')} | {_ci(b, 'mae')} | {u['lightgbm_pipeline']['bias']:+.3f} / "
                 f"{u['step8b_pipeline']['bias']:+.3f} | {d['endpoint_states'][f'{s}_unconditional_rmse']} |")
    L += ["\n## Conditional on playing (separate population)\n",
          "| Stat | n | MAE LGBM / 8B | RMSE LGBM / 8B | ΔRMSE [95% CI] | ΔMAE [95% CI] |", "|---|---|---|---|---|---|"]
    for s, x in m["stats"].items():
        c = x["conditional"]
        L.append(f"| {s} | {c['n']:,} | {c['lightgbm']['mae']:.4f} / {c['step8b']['mae']:.4f} | "
                 f"{c['lightgbm']['rmse']:.4f} / {c['step8b']['rmse']:.4f} | {_ci(c['lightgbm_vs_step8b'], 'rmse')} | "
                 f"{_ci(c['lightgbm_vs_step8b'], 'mae')} |")
    L += ["\n## Decision rules\n", "| NO-GO condition | Triggered |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in d["no_go_conditions"].items()]
    L += ["\n| GO condition | Met |", "|---|---|"] + [f"| {k} | {v} |" for k, v in d["go_conditions"].items()]
    L += [f"\nParticipation ECE {d['participation_ece']:.4f}; decile gap ratios " +
          ", ".join(f"{s} {g['ratio']:.3f}" for s, g in d["decile_gaps"].items()) +
          f"; reliable subgroups over +5% RMSE: {d['subgroups_over_5pct']}\n",
          "## Populations\n", f"Test window {pop['test_window']}; exclusions: `{json.dumps(pop['exclusions'])}`\n"]
    return "\n".join(L) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--approved-protocol-sha256", required=True)
    p.add_argument("--ci-evidence", required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    a = p.parse_args(argv)
    docs = run(a.read_only, a.out, a.approved_protocol_sha256, a.ci_evidence, json.loads(a.manifest.read_text()),
               pe.load_correction_specs())
    print(json.dumps(docs["decision.json"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
