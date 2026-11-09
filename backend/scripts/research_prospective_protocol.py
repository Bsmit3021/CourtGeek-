"""Step 8D.3F: write and hash the prospective evaluation protocol. RESEARCH_ONLY.

    .venv/bin/python -m backend.scripts.research_prospective_protocol --out DIR     # write protocol.json + PROTOCOL_SHA256
    .venv/bin/python -m backend.scripts.research_prospective_protocol --verify DIR  # re-measure and compare

Every frozen input is hashed from disk and checked against protocol v2 before anything is written.
No warehouse, prediction or test-split file is opened.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.research import prospective_protocol as pp  # noqa: E402

R = ROOT / "backend/data/research"
PROTOCOL_V2 = R / "player_pipeline/step8d0-8d54345b/protocol.json"
DIRS = {"8b": R / "player_baselines/step8b-8d54345b", "8c1": R / "player_minutes_lgbm/step8c1-8d54345b",
        "8c2": R / "player_stats_lgbm/step8c2-8d54345b", "8c3": R / "player_participation_lgbm/step8c3-8d54345b"}
INTERVALS = R / "player_uncertainty/step8d2-8d54345b/intervals.json"
DEFAULT_OUT = R / "prospective/protocol-1"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def frozen_inputs() -> Dict[str, Any]:
    v2 = json.loads(PROTOCOL_V2.read_text())
    models = {}
    for rel, want in v2["frozen_inputs"]["model_files_sha256"].items():
        got = sha(DIRS[rel.split("/", 1)[0]] / rel.split("/", 1)[1])
        if got != want:
            raise SystemExit(f"frozen model {rel} does not match protocol v2")
        models[rel] = got
    ivl = json.loads(INTERVALS.read_text())["stats"]
    offsets = {s: {lvl: ivl[s]["methods"][pp.INTERVAL_METHOD][lvl]["offsets"] for lvl in ("0.5", "0.8", "0.9")}
               for s in pp.STATS}
    return {
        "protocol_v2_sha256": sha(PROTOCOL_V2),
        "protocol_v2_version": v2["version"],
        "model_files_sha256": models,
        "feature_schemas_sha256": {k: sha(d / "feature_schema.json") for k, d in sorted(DIRS.items())},
        "interval_source_sha256": sha(INTERVALS),
        "interval_method": pp.INTERVAL_METHOD,
        "interval_offsets": offsets,
        "baseline_selection": v2["predictions"]["step8b_pipeline"],
        "challenger": v2["predictions"]["lightgbm_pipeline"],
        "record_schemas": {"snapshot": "pregame-snapshot-2", "prediction_required": "pregame-prediction-2",
                           "prediction_current": "pregame-prediction-1 (lacks record_created_at_utc and 8B values; not eligible)",
                           "outcome": "prospective-outcome-1"},
    }


def build() -> Dict[str, Any]:
    p = pp.build_protocol(frozen_inputs())
    errs = pp.validate_protocol(p)
    if errs:
        raise SystemExit(f"protocol invalid: {errs}")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--out", type=Path)
    a.add_argument("--verify", type=Path)
    args = a.parse_args(argv)
    p = build()
    digest = pp.protocol_sha256(p)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "protocol.json").write_text(json.dumps(p, indent=2, sort_keys=True) + "\n")
        (args.out / "PROTOCOL_SHA256").write_text(digest + "\n")
    if args.verify:
        stored = json.loads((args.verify / "protocol.json").read_text())
        ok = stored == p and pp.protocol_sha256(stored) == (args.verify / "PROTOCOL_SHA256").read_text().strip() == digest
        print(json.dumps({"verified": ok, "sha256": digest}))
        return 0 if ok else 1
    print(digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
