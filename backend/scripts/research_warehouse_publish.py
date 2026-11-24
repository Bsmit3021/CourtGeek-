"""Step 8D.3C: package and (only when asked) publish an immutable research warehouse release. RESEARCH_ONLY.

    # package + read-only checks (immutability setting, tag free). Writes only OUT; publishes nothing.
    .venv/bin/python -m backend.scripts.research_warehouse_publish --db WH.sqlite --out DIR --repo OWNER/NAME \
        --target-commitish SHA [--parent-release TAG] [--generated-at ISO]

    # the same, then publish (owner-approved runs only)
    ... --publish

Validation reuses the project's validators (`validate_warehouse_integrity` checks via the 8D.3D
research validator). Open reconciliation exceptions and unavailable games from the coverage
manifest are LISTED in the manifest (`unreconciled_games`, `quarantined_games`), never hidden. A
failed validation builds no manifest. Packaging, the manifest contract, tag generation and every hash
are `warehouse_release`'s own; the publisher is `warehouse_release.Publisher`.

Exit codes: 0 planned or published, 2 usage, 3 refused (nothing published), 5 published release failed
verification (HALT: an immutable release exists that consumers will refuse).
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend/scripts"))

from backend.scripts import research_warehouse_topup as rt  # noqa: E402
from backend.services.research import warehouse_release as wr  # noqa: E402
from backend.services.research import warehouse_topup as wt  # noqa: E402

EXIT_OK, EXIT_REFUSED, EXIT_HALT = 0, 3, 5
OPEN_EXCEPTION = ("known_unresolved", "provider_inconsistency")


def plain(value: Any) -> Any:
    """The validator's findings as plain JSON.

    `validate` returns some findings as dataclasses (`TeamGameFinding`), and the manifest is
    sealed by canonicalising it with `json.dumps`. Embedding the objects raised TypeError from
    inside `build_manifest`, after validation had already passed, so a warehouse carrying any
    team-game finding could not be released at all. They are converted here, never dropped:
    the findings are the evidence the manifest exists to carry.
    """
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return plain(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


def validation_for(db: Path, validator: wt.Validator) -> Dict[str, Any]:
    v = wt.validate(db, validator)
    m = validator.manifest
    return {"status": "pass" if v["ok"] else "fail",
            "validate_warehouse_integrity": "pass" if not v["integrity_failures"] else "fail",
            "research_validator": "pass" if v["ok"] else "fail", "checks": plain(v),
            "coverage_manifest_sha256": hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest(),
            "unreconciled_games": sorted({str(e["game_id"]) for e in m.get("reconciliation_exceptions") or []
                                          if e.get("status") in OPEN_EXCEPTION}),
            "quarantined_games": sorted({str(e["game_id"]) for e in m.get("unavailable_games") or []})}


def main(argv: Optional[Sequence[str]] = None, *, runner: wr.Runner = wr.gh_runner,
         validator: Optional[wt.Validator] = None, clock=lambda: datetime.now(timezone.utc)) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, required=True, help="the validated warehouse SQLite to release")
    p.add_argument("--out", type=Path, required=True, help="new package directory (must not exist)")
    p.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), help="destination OWNER/NAME")
    p.add_argument("--target-commitish", required=True, help="40-hex commit the release tag points at")
    p.add_argument("--role", default="prospective_base", choices=wr.ROLES)
    p.add_argument("--parent-release")
    p.add_argument("--generated-at", help="ISO time (default: now)")
    p.add_argument("--builder", default="build_warehouse --current-season")
    p.add_argument("--publish", action="store_true", help="actually create the release (owner-approved runs only)")
    a = p.parse_args(argv)
    if not a.repo:
        p.error("--repo is required (or set GITHUB_REPOSITORY)")
    try:
        gen = wr.parse_time(a.generated_at) if a.generated_at else clock()
        publisher = wr.Publisher(a.repo, runner, cache_dir=a.out.parent / f".{a.out.name}-verify-cache", clock=clock)
    except ValueError as exc:
        p.error(str(exc))
    try:
        val = validation_for(a.db, validator or rt.validator())
        if val["status"] != "pass":
            raise wr.PublishRefused("validation_failed", json.dumps(val["checks"], default=str)[:500])
        pkg = wr.package(a.db, a.out, role=a.role, generated_at=gen, parent_release=a.parent_release,
                         source={"builder": a.builder, "commit": a.target_commitish,
                                 "workflow_run_id": os.environ.get("GITHUB_RUN_ID"), "production_asset_digest": None},
                         validation=val)
        r = publisher.publish(pkg, target_commitish=a.target_commitish, dry_run=not a.publish)
        code = EXIT_OK
    except wr.ReleaseRefused as exc:
        r = {"status": "refused", "reason": exc.reason, "detail": exc.detail, "halt": exc.halt}
        code = EXIT_HALT if exc.halt else EXIT_REFUSED
    except FileExistsError as exc:
        r, code = {"status": "refused", "reason": "package_dir_exists", "detail": str(exc)}, EXIT_REFUSED
    print(json.dumps({**r, "exit_code": code}, indent=2, sort_keys=True, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
