"""WP-F.2A: build the labelled threshold dataset. RESEARCH_ONLY; nothing is published.

    .venv/bin/python -m backend.scripts.research_threshold_dataset \
        --warehouse backend/data/warehouse.sqlite --out DIR

Reads the warehouse immutable and query-only through the same loader Step 8B
uses, so the eligibility rules, feature cutoffs and chronological splits are
the established ones rather than a second copy. Writes:

    manifest.json   config, grids, counts by target/threshold/split, warnings
    rows.csv.gz     one row per (player-game, threshold) with its outcome

No probability is estimated, nothing is calibrated, and no accuracy is
claimed. The thresholds are a research grid derived from the training split's
observed values; they are not sportsbook lines and are labelled as such.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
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
from backend.services.research import threshold_dataset as td  # noqa: E402


def pe_corrections_dir() -> Path:
    return Path(pe.CORRECTIONS_DIR)

ROW_FIELDS = ("game_id", "athlete_id", "stat", "threshold", "outcome", "observed",
              "start", "cutoff", "split", "threshold_source")


def load_items(warehouse: Path, manifest_path: Path | None = None,
               corrections: Path | None = None):
    """The Step 8B items, through Step 8B's own loader and its own inputs.

    The coverage manifest and the correction specs are the ones Step 8B
    passes, so eligibility here is decided by the same rules and the same
    pending-correction list rather than a reconstruction of them.
    """
    import research_player_baselines as rpb  # noqa: E402  (scripts dir on path)
    import validate_warehouse_integrity as v  # noqa: E402
    from backend.services.data import player_eligibility as pe  # noqa: E402

    manifest = json.loads((manifest_path or v.COVERAGE_MANIFEST).read_text())
    specs = (pe.load_correction_specs(corrections) if corrections
             else pe.load_correction_specs())
    items, info = rpb.load(warehouse, manifest, specs)
    return items, info, specs


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def provenance_of(warehouse: Path, specs: Sequence[Dict[str, Any]],
                  corrections: Optional[Path]) -> Dict[str, Any]:
    """The exact inputs, pinned by digest.

    A count in the manifest is only meaningful beside the warehouse it came
    from and the corrections that were applied to eligibility, so both are
    recorded by hash rather than by name.
    """
    return {
        "warehouse_path": str(warehouse),
        "warehouse_sqlite_sha256": sha256_file(warehouse),
        "corrections_dir": str(corrections) if corrections else str(pe.CORRECTIONS_DIR),
        "correction_specs": [
            {"id": s.get("id"),
             "allowlist_rows": len(s.get("allowlist") or []),
             "spec_sha256": hashlib.sha256(
                 json.dumps(s, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
            for s in specs
        ],
    }


def write(dataset: td.Dataset, out: Path, provenance: Dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=False)
    (out / "manifest.json").write_text(
        json.dumps(td.manifest(dataset, provenance), indent=1, sort_keys=True) + "\n")
    with gzip.open(out / "rows.csv.gz", "wt", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(ROW_FIELDS))
        writer.writeheader()
        for row in dataset.rows:
            writer.writerow({k: getattr(row, k) for k in ROW_FIELDS})


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--warehouse", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="must not exist yet")
    parser.add_argument("--manifest", type=Path, default=None, help="coverage manifest; 8B's by default")
    parser.add_argument("--corrections", type=Path, default=None,
                        help="correction specs directory; required to reproduce 8B's eligibility")
    parser.add_argument("--allow-missing-corrections", action="store_true",
                        help="build without correction specs; eligibility will NOT match 8B")
    args = parser.parse_args(argv)

    if not args.warehouse.exists():
        raise SystemExit(f"warehouse not found: {args.warehouse}")

    items, info, specs = load_items(args.warehouse, args.manifest, args.corrections)
    if not specs and not args.allow_missing_corrections:
        # Fail closed. A checkout without the correction specs produces a
        # different, larger eligible set with no error, and the difference is
        # small enough to pass for noise. Refusing is the only way that does
        # not end in two incompatible datasets both called the same thing.
        raise SystemExit(
            "no correction specs found; eligibility would differ from the published 8B splits.\n"
            f"  looked in: {args.corrections or pe_corrections_dir()}\n"
            "  pass --corrections DIR, or --allow-missing-corrections to proceed deliberately")
    dataset = td.build(items, td.Config())
    provenance = provenance_of(args.warehouse, specs, args.corrections)
    print(f"warehouse integrity: {info}  correction specs: {len(specs)}")
    print(f"warehouse sha256: {provenance['warehouse_sqlite_sha256']}")
    write(dataset, args.out, provenance)

    counts = dataset.counts
    print(f"rows {counts['rows_total']}  by split {counts['by_split']}")
    print(f"thresholds per stat {counts['thresholds_per_stat']}")
    for warning in dataset.warnings:
        print(f"  thin: {warning}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
