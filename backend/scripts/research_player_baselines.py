"""Step 8B: fit and evaluate baseline player models. RESEARCH_ONLY, provisional.

    python -m backend.scripts.research_player_baselines --read-only PATH --out DIR

Reads the warehouse immutable and query-only, refuses one that fails any
integrity check, and writes the evidence to DIR:

  warehouse.json         input SHA-256 and the 24-check validation result
  config.json            the exact configuration
  feature_schema.json    feature schema version, names and banned fields
  split_manifest.json    split boundaries, counts and frozen test-key digests
  test_keys.json.gz      the frozen test sample keys, per target
  selection.json         baselines chosen on validation, written before test
  metrics.json           validation metrics (all candidates), test (selected)
  logistic_model.json    fitted participation model parameters
  predictions.csv.gz     validation and test prediction snapshots
  eligibility.json       the Task 4 eligibility report for this warehouse
  REPORT.md              summary

A second run into the same DIR must reproduce the frozen test keys or it stops.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.services.data import player_eligibility as pe  # noqa: E402
from backend.services.data import player_features as pf  # noqa: E402
from backend.services.research import player_baselines as pb  # noqa: E402
import report_training_eligibility as report  # noqa: E402
import validate_warehouse_integrity as v  # noqa: E402

AS_OF_LIMITATION = (
    "Values are the warehouse's current values, which can include ESPN corrections published after "
    "a game. observed_at is a local ingest clock and the 2024-25 and 2025-26 seasons were backfilled "
    "long after they were played, so the data cannot be replayed as known on the day. Corrections "
    "are rare (8 archived rows of 73,448) and touch only post-game box-score values.")


def dump(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc, indent=2, sort_keys=True, default=str) + "\n")


def gz_write(path: Path, text: str) -> None:
    with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as z:
        z.write(text.encode())


def load(path: Path, manifest: Dict[str, Any], specs):
    warehouse = v.open_read_only(path)
    conn = warehouse.conn
    try:
        checks = v.run_checks(warehouse)
        player_checks, _ = v.run_player_checks(warehouse, manifest=manifest)
        checks += player_checks
        observations = pe.load_observations(conn)
        ctx = pe.build_context(conn, manifest, specs)
        verdicts = pe.evaluate_rows(observations, ctx)
        unknown = pe.unknown_appearances(observations, ctx)
        home = {str(r["game_id"]): int(r["home_team_id"]) for r in conn.execute("SELECT game_id, home_team_id FROM games")}
    finally:
        conn.close()
    failed = [f"{c.name}: {c.detail}" for c in checks if not c.passed]
    samples = pf.build_features(verdicts, home, unknown)
    return pb.build_items(verdicts, samples), {"checks": len(checks), "passed": len(checks) - len(failed),
                                               "failures": failed}


def run(path: Path, out: Path, config: pb.Config, manifest: Dict[str, Any], specs) -> pb.Result:
    out.mkdir(parents=True, exist_ok=True)
    items, validation = load(path, manifest, specs)
    if validation["failures"]:
        raise SystemExit(f"warehouse failed integrity checks: {validation['failures']}")
    sha = report.file_sha256(path)
    dump(out / "warehouse.json", {"label": pb.LABEL, "sqlite_sha256": sha, "integrity": validation,
                                  "as_of_limitation": AS_OF_LIMITATION})
    dump(out / "config.json", {"label": pb.LABEL, "version": pb.VERSION, **asdict(config)})
    feature_names = sorted(items[0].sample.features) if items else []
    pf.assert_feature_names_safe(feature_names)
    dump(out / "feature_schema.json", {"version": pb.FEATURE_SCHEMA_VERSION, "features": feature_names,
                                       "logistic_inputs": list(pb.LOGISTIC_INPUTS), "windows": list(pf.WINDOWS),
                                       "postgame_lag_hours": pf.POSTGAME_LAG.total_seconds() / 3600,
                                       "banned": sorted(pf.BANNED_FEATURES)})

    previous = out / "split_manifest.json"
    frozen = json.loads(previous.read_text())["test_keys_sha256"] if previous.exists() else None

    def on_frozen(split_manifest):
        if frozen is not None and frozen != split_manifest["test_keys_sha256"]:
            raise SystemExit("the frozen test set in this directory does not match this run; use a new --out")
        dump(previous, {**split_manifest, "warehouse_sqlite_sha256": sha})

    result = pb.run(items, config, on_frozen=on_frozen, on_selected=lambda s: dump(out / "selection.json", s))

    parts = pb.datasets(pb.split(items, config))
    gz_write(out / "test_keys.json.gz", json.dumps({t: sorted(i.key for i in d["test"]) for t, d in parts.items()},
                                                   sort_keys=True))
    dump(out / "metrics.json", {**result.metrics, "warehouse_sqlite_sha256": sha, "as_of_limitation": AS_OF_LIMITATION})
    dump(out / "logistic_model.json", {"label": pb.LABEL, "inputs": list(pb.LOGISTIC_INPUTS), **result.logistic})
    columns = sorted({k for p in result.predictions for k in p} - {"split", "target", "key", "start", "y"})
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["split", "target", "key", "start", "y", *columns], lineterminator="\n")
    w.writeheader()
    for p in result.predictions:
        w.writerow({k: (f"{x:.6f}" if isinstance(x, float) else x) for k, x in p.items()})
    gz_write(out / "predictions.csv.gz", buf.getvalue())
    dump(out / "eligibility.json", report.build_report(path, manifest, specs))
    (out / "REPORT.md").write_text(markdown(result, sha))
    return result


def _fmt(m: Dict[str, Any], keys) -> str:
    return " | ".join(f"{m[k]:.4f}" for k in keys)


def markdown(r: pb.Result, sha: str) -> str:
    sel = r.selection["selected"]
    lines = [f"# Step 8B player baselines — {pb.LABEL}, provisional\n",
             f"Warehouse SQLite `{sha}`. {AS_OF_LIMITATION}\n", "## Splits\n",
             "| Split | Samples | Games | First | Last |", "|---|---|---|---|---|"]
    for name, s in r.split_manifest["splits"].items():
        lines.append(f"| {name} | {s['samples']:,} | {s['games']:,} | {s['first']} | {s['last']} |")
    lines += ["\n| Target | Train | Validation | Test |", "|---|---|---|---|"]
    for t, d in r.split_manifest["eligible"].items():
        lines.append(f"| {t} | {d['train']:,} | {d['validation']:,} | {d['test']:,} |")
    lines += ["\n## Participation (validation)\n", "| Baseline | Brier | Log loss | ECE |", "|---|---|---|---|"]
    for n, m in r.metrics["validation"]["participation"].items():
        lines.append(f"| {n}{' **selected**' if n == sel['participation'] else ''} | {m['brier']:.4f} | "
                     f"{m['log_loss']:.4f} | {m['calibration']['ece']:.4f} |")
    for t in pb.VALUE_TARGETS:
        lines += [f"\n## {t} (validation)\n", "| Baseline | MAE | RMSE | Bias |", "|---|---|---|---|"]
        for n, m in r.metrics["validation"][t].items():
            lines.append(f"| {n}{' **selected**' if n == sel[t] else ''} | {_fmt(m, ('mae', 'rmse', 'bias'))} |")
    lines += ["\n## Frozen test set (selected baselines only)\n", "| Target | Baseline | n | Metrics |", "|---|---|---|---|"]
    for t, d in r.metrics["test_selected_only"].items():
        (n, m), = d.items()
        stats = (f"Brier {m['brier']:.4f}, log loss {m['log_loss']:.4f}, ECE {m['calibration']['ece']:.4f}"
                 if t == "participation" else f"MAE {m['mae']:.4f}, RMSE {m['rmse']:.4f}, bias {m['bias']:.4f}")
        lines.append(f"| {t} | {n} | {m['n']:,} | {stats} |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--read-only", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--manifest", type=Path, default=v.COVERAGE_MANIFEST)
    args = p.parse_args(argv)
    result = run(args.read_only, args.out, pb.Config(), json.loads(args.manifest.read_text()),
                 pe.load_correction_specs())
    print(json.dumps(result.selection, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
