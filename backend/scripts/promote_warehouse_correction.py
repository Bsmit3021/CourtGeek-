"""Promote a reviewed player-line correction into the published warehouse.

A correction is a committed spec (`backend/data/corrections/<id>/spec.json`)
plus the archived ESPN payloads it was audited from. The payloads are
authentic evidence retained outside git (pending licensing review): pass their
directory with `--evidence DIR` (default: the spec's directory). Promotion
verifies every payload against the spec's SHA-256 and line hashes before it
touches the workflow or the release, and refuses to start without them. The spec pins every
player line of every game it touches, the exact rows that may change (an
allowlist with before/after values and hashes), the reconciliation
exceptions it resolves, and the classification the warehouse must show
before and after.

`promote` runs every step in one invocation, so the candidate is always
built from the production asset it replaces:

  1. hold the daily workflow (disable it, then require no queued or running run)
  2. require the production asset digest the operator reviewed
  3. download it, keep a verified local backup, and validate it as it stands
  4. rebuild the candidate on it and require exactly the allowlisted change
  5. validate the candidate with the resolved manifest it will ship with
  6. upload the candidate under a staging name and verify it by download
  7. re-check that production is the same asset (id and digest) it was built from
  8. swap by renaming: production becomes the rollback asset, staging becomes
     `warehouse.sqlite.gz`. The asset is never deleted and re-uploaded, so the
     only gap is between two rename calls, and the daily restore fails closed
     in that gap rather than rebuilding.
  9. verify the published asset by download, digest and full validation
 10. stamp `resolved_at` with the publication time and write the manifest
     atomically, then validate the published warehouse against those bytes
 11. release the workflow

Any failure after step 6 rolls the release back to the original asset and
restores the manifest. A failure that cannot be rolled back leaves the
workflow disabled, because a daily run would otherwise build on a broken
release. Every step is journaled, so `rollback --journal` recovers from a
process that died mid-swap.

Nothing touches GitHub without `--execute`. `--local-release DIR` runs the
whole procedure against a directory that stands in for the release, which
is how the dry-run and the tests exercise it.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.data.player_box import parse_box_score  # noqa: E402
from backend.services.data.player_ingest import ingest_box_score  # noqa: E402
from backend.services.data.warehouse import Warehouse  # noqa: E402

PRODUCTION_ASSET = "warehouse.sqlite.gz"
RELEASE_TAG = "warehouse-latest"
WORKFLOW = "daily_forecast.yml"
MANIFEST = ROOT / "backend/data/coverage/player_game_gaps.json"
#: Columns a correction may change besides the allowlisted statistic.
BOOKKEEPING = {"source_hash", "observed_at", "fetched_at"}
STATS = ("did_not_play", "dnp_reason", "starter", "ejected", "minutes", "pts", "reb", "ast")
ACTIVE_RUN_STATES = {"queued", "in_progress", "waiting", "requested", "pending"}


class PromotionError(RuntimeError):
    """A check failed; nothing was published, or what was published was rolled back."""


class RollbackFailed(RuntimeError):
    """The release could not be restored. The workflow is left disabled."""


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def gzip_deterministic(src: Path, dest: Path) -> None:
    """Same input, same bytes: no name or timestamp in the gzip header."""
    with open(src, "rb") as raw, open(dest, "wb") as out:
        with gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0, compresslevel=6) as z:
            shutil.copyfileobj(raw, z, 1 << 20)


def gunzip(src: Path, dest: Path) -> None:
    with gzip.open(src, "rb") as z, open(dest, "wb") as out:
        shutil.copyfileobj(z, out, 1 << 20)


# --------------------------------------------------------------------------- spec


@dataclass
class Spec:
    path: Path
    doc: Dict[str, Any]

    @property
    def id(self) -> str:
        return self.doc["id"]

    @property
    def games(self) -> List[Dict[str, Any]]:
        return self.doc["games"]

    @property
    def allowlist(self) -> Dict[Tuple[str, str], Dict[str, Any]]:
        return {(a["game_id"], a["athlete_id"]): a for a in self.doc["allowlist"]}

    @property
    def resolves(self) -> List[Tuple[str, str]]:
        return [(r["game_id"], r["team_espn_id"]) for r in self.doc["resolves"]]


def load_spec(path: Path) -> Spec:
    spec = Spec(Path(path), json.loads(Path(path).read_text()))
    game_ids = [g["game_id"] for g in spec.games]
    excluded = {g["game_id"] for g in spec.doc.get("excluded_games", [])}
    if len(set(game_ids)) != len(game_ids):
        raise PromotionError("spec lists a game twice")
    if excluded & set(game_ids):
        raise PromotionError(f"spec applies an excluded game: {sorted(excluded & set(game_ids))}")
    allow = spec.doc["allowlist"]
    if len(spec.allowlist) != len(allow):
        raise PromotionError("spec allowlists a row twice")
    for a in allow:
        if a["game_id"] not in game_ids:
            raise PromotionError(f"allowlisted row {a['game_id']}/{a['athlete_id']} is not in a spec game")
        if a["field"] not in STATS or a["before"] == a["after"] or a["before_hash"] == a["after_hash"]:
            raise PromotionError(f"allowlisted row {a['game_id']}/{a['athlete_id']} is malformed")
        if spec.games[game_ids.index(a["game_id"])]["line_hashes"].get(a["athlete_id"]) != a["after_hash"]:
            raise PromotionError(f"allowlisted row {a['game_id']}/{a['athlete_id']} does not match its payload")
    return spec


def load_payloads(spec: Spec, evidence_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Each archived payload, verified byte for byte and line for line.

    Fails closed: a missing, unreadable or altered payload is a PromotionError.
    """
    root = Path(evidence_dir) if evidence_dir is not None else spec.path.parent
    missing = [g["payload"] for g in spec.games if not (root / g["payload"]).is_file()]
    if missing:
        raise PromotionError(f"authentic ESPN evidence is unavailable under {root}: missing {missing}. "
                             "Restore the externally retained payloads and pass --evidence DIR")
    parsed = {}
    for game in spec.games:
        try:
            raw = gzip.decompress((root / game["payload"]).read_bytes())
        except (OSError, EOFError, gzip.BadGzipFile) as exc:
            raise PromotionError(f"{game['game_id']}: payload is unreadable: {exc}") from exc
        if hashlib.sha256(raw).hexdigest() != game["payload_sha256"]:
            raise PromotionError(f"{game['game_id']}: payload does not match its recorded SHA-256")
        box = parse_box_score(json.loads(raw))
        if box.game_id != game["game_id"] or not box.is_final:
            raise PromotionError(f"{game['game_id']}: payload is not this game's final box score")
        hashes = {l.athlete_id: l.source_hash for l in box.lines}
        if hashes != game["line_hashes"]:
            raise PromotionError(f"{game['game_id']}: parsed lines do not match the recorded line hashes")
        parsed[game["game_id"]] = box
    return parsed


# --------------------------------------------------------------------------- build


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table_digests(path: Path) -> Dict[str, Tuple[int, str]]:
    conn = _ro(path)
    out = {}
    for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY 1"):
        h, n = hashlib.sha256(), 0
        for row in conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
            h.update(repr(tuple(row)).encode())
            n += 1
        out[name] = (n, h.hexdigest())
    conn.close()
    return out


def _player_rows(conn, game_ids: Optional[Sequence[str]] = None) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    sql = "SELECT * FROM courtgeek_player_games"
    params: Tuple = ()
    if game_ids is not None:
        sql += f" WHERE game_id IN ({','.join('?' * len(game_ids))})"
        params = tuple(game_ids)
    return {(r["provider"], r["game_id"], r["athlete_id"]): dict(r) for r in conn.execute(sql, params)}


def check_base(base: Path, spec: Spec) -> None:
    """Production must hold the audited pre-correction state for every spec game."""
    conn = _ro(base)
    try:
        allow = spec.allowlist
        for game in spec.games:
            g = game["game_id"]
            stored = {a: r for (_, gg, a), r in _player_rows(conn, [g]).items()}
            if set(stored) != set(game["line_hashes"]):
                raise PromotionError(f"{g}: production lines differ from the payload's (new or missing players)")
            for athlete, after_hash in game["line_hashes"].items():
                row, entry = stored[athlete], allow.get((g, athlete))
                expected = entry["before_hash"] if entry else after_hash
                if row["source_hash"] != expected:
                    raise PromotionError(f"{g}/{athlete}: production hash is not the audited one")
                if entry and row[entry["field"]] != entry["before"]:
                    raise PromotionError(f"{g}/{athlete}: production {entry['field']} is not {entry['before']}")
    finally:
        conn.close()


def build_candidate(base: Path, out: Path, spec: Spec, payloads: Dict[str, Any],
                    observed_at: str) -> Dict[str, Any]:
    """Apply the spec to a copy of `base` and prove only the allowlist changed."""
    check_base(base, spec)
    shutil.copyfile(base, out)
    before = table_digests(base)
    allow = spec.allowlist
    games = {g["game_id"]: g for g in spec.games}

    warehouse = Warehouse(out)
    try:
        results = {}
        for g, box in payloads.items():
            r = ingest_box_score(warehouse, box, fetched_at=games[g]["retrieved_at"], observed_at=observed_at)
            expected = sum(1 for (gg, _) in allow if gg == g)
            if (r.inserted, r.updated, r.corrections_archived, r.coverage_gaps) != (0, expected, expected, []):
                raise PromotionError(f"{g}: ingest did not change exactly the allowlisted rows: {r}")
            results[g] = {"updated": r.updated, "unchanged": r.unchanged}
        warehouse.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for g, box in payloads.items():
            r = ingest_box_score(warehouse, box, fetched_at=games[g]["retrieved_at"], observed_at=observed_at)
            if r.updated or r.inserted or r.corrections_archived:
                raise PromotionError(f"{g}: reapplying the correction changed the warehouse again")
        warehouse.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        warehouse.close()

    after = table_digests(out)
    changed = {t for t in set(before) | set(after) if before.get(t) != after.get(t)}
    if not changed <= {"courtgeek_player_games", "courtgeek_player_game_corrections"}:
        raise PromotionError(f"tables outside the player tables changed: {sorted(changed)}")

    b, c = _ro(base), _ro(out)
    try:
        rb, rc = _player_rows(b), _player_rows(c)
        if rb.keys() != rc.keys():
            raise PromotionError("player rows were added or removed")
        diffs = {}
        for key in rb:
            cols = {f for f in rb[key] if rb[key][f] != rc[key][f]}
            if cols:
                diffs[key[1:]] = cols
        if set(diffs) != set(allow):
            raise PromotionError(f"changed rows are not the allowlist: {sorted(set(diffs) ^ set(allow))}")
        for key, cols in diffs.items():
            entry, row = allow[key], rc[("espn", *key)]
            if cols - BOOKKEEPING != {entry["field"]}:
                raise PromotionError(f"{key}: changed columns {sorted(cols)}")
            if row[entry["field"]] != entry["after"] or row["source_hash"] != entry["after_hash"]:
                raise PromotionError(f"{key}: corrected value is not the audited one")
        corr_b = [tuple(r) for r in b.execute("SELECT * FROM courtgeek_player_game_corrections ORDER BY rowid")]
        corr_c = c.execute("SELECT * FROM courtgeek_player_game_corrections ORDER BY rowid").fetchall()
        if [tuple(r) for r in corr_c[:len(corr_b)]] != corr_b:
            raise PromotionError("existing correction history changed")
        archived = {(r["game_id"], r["athlete_id"]): (r["source_hash"], r["superseded_by_hash"])
                    for r in corr_c[len(corr_b):]}
        if archived != {k: (a["before_hash"], a["after_hash"]) for k, a in allow.items()}:
            raise PromotionError("the archive does not hold exactly the superseded production rows")
        for p in spec.doc.get("preserved_corrections", []):
            if not c.execute("SELECT 1 FROM courtgeek_player_game_corrections WHERE game_id = ? AND athlete_id = ?",
                             (p["game_id"], p["athlete_id"])).fetchone():
                raise PromotionError(f"preserved correction {p} is missing")
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        fk = len(c.execute("PRAGMA foreign_key_check").fetchall())
        if integrity != "ok" or fk:
            raise PromotionError(f"candidate integrity {integrity!r}, {fk} foreign-key violations")
    finally:
        b.close()
        c.close()
    return {"games": results, "changed_rows": len(diffs), "corrections_before": len(corr_b),
            "corrections_after": len(corr_c), "integrity": integrity, "foreign_key_violations": fk}


# --------------------------------------------------------------------------- manifest


def resolve_manifest(manifest: Dict[str, Any], spec: Spec, *, resolved_at: str,
                     base_sha256: str, candidate_sha256: str) -> Dict[str, Any]:
    """The manifest with exactly the spec's exceptions moved to `resolved`."""
    out = copy.deepcopy(manifest)
    wanted = {(r["game_id"], r["team_espn_id"]): r for r in spec.doc["resolves"]}
    games = {g["game_id"]: g for g in spec.games}
    seen = set()
    for entry in out["reconciliation_exceptions"]:
        key = (entry["game_id"], entry["team_espn_id"])
        if key not in wanted:
            continue
        if entry["status"] != "known_unresolved" or entry["reason"] != wanted[key]["reason"]:
            raise PromotionError(f"{key}: manifest entry is {entry['status']}/{entry['reason']}, not open")
        entry["status"] = "resolved"
        entry["resolution"] = {
            "resolved_at": resolved_at,
            "correction": spec.id,
            "base_sha256": base_sha256,
            "candidate_sha256": candidate_sha256,
            "evidence": [{
                "source": "espn_summary",
                "retrieved_at": games[key[0]]["retrieved_at"],
                "detail": (f"Correction {spec.id}: the archived ESPN summary (sha256 "
                           f"{games[key[0]]['payload_sha256'][:16]}) was applied through ingest_box_score; "
                           "only the allowlisted rows changed and the player lines now equal the team total."),
            }],
        }
        seen.add(key)
    if seen != set(wanted):
        raise PromotionError(f"manifest has no open entry for {sorted(set(wanted) - seen)}")
    untouched = lambda m: [e for e in m["reconciliation_exceptions"]
                           if (e["game_id"], e["team_espn_id"]) not in wanted]
    if untouched(out) != untouched(manifest) or any(
            out[k] != manifest[k] for k in manifest if k != "reconciliation_exceptions"):
        raise PromotionError("resolving the manifest changed an unrelated entry")
    return out


def manifest_bytes(manifest: Dict[str, Any]) -> bytes:
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()


def write_atomically(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".promote-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- validation


@dataclass
class Validation:
    passed: int
    total: int
    tally: Dict[str, int]
    failures: List[str] = field(default_factory=list)
    zero_minute: str = ""

    @property
    def ok(self) -> bool:
        return self.passed == self.total


def validate_warehouse(path: Path, manifest: Dict[str, Any]) -> Validation:
    """Every integrity check plus every player check, on a read-only handle."""
    sys.path.insert(0, str(ROOT / "backend/scripts"))
    import validate_warehouse_integrity as v

    warehouse = v.open_read_only(path)
    try:
        checks = v.run_checks(warehouse)
        player_checks, findings = v.run_player_checks(warehouse, manifest=manifest)
        checks += player_checks
    finally:
        warehouse.conn.close()
    zero = next((c.detail for c in checks if c.name == "zero_minute_appearances"), "")
    return Validation(sum(c.passed for c in checks), len(checks),
                      dict(Counter(f.classification for f in findings)),
                      [f"{c.name}: {c.detail}" for c in checks if not c.passed], zero)


def require(validation: Validation, expected: Dict[str, int], label: str, spec: Spec) -> None:
    if not validation.ok:
        raise PromotionError(f"{label}: {validation.total - validation.passed} checks failed: {validation.failures}")
    if validation.tally != expected:
        raise PromotionError(f"{label}: classification {validation.tally}, expected {expected}")
    count = spec.doc.get("zero_minute_baseline_count")
    if count is not None and not validation.zero_minute.startswith(f"{count} of {count} "):
        raise PromotionError(f"{label}: zero-minute baseline is not {count} of {count}: {validation.zero_minute}")


# --------------------------------------------------------------------------- release


@dataclass
class Asset:
    id: str
    name: str
    digest: Optional[str]   # "sha256:<hex>", None while an upload is incomplete
    state: str = "uploaded"


class LocalRelease:
    """A directory standing in for the GitHub release, with fault injection."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "index.json"
        if not self.index_path.exists():
            self._save({"next": 1, "assets": {}})
        #: name of a step -> exception to raise there (tests only)
        self.faults: Dict[str, BaseException] = {}

    def _load(self):
        return json.loads(self.index_path.read_text())

    def _save(self, doc):
        self.index_path.write_text(json.dumps(doc, indent=2))

    def _fault(self, step: str) -> None:
        if step in self.faults:
            raise self.faults.pop(step)

    def seed(self, path: Path, name: str) -> Asset:
        return self.upload(path, name)

    def assets(self) -> List[Asset]:
        doc = self._load()
        return [Asset(i, a["name"], a["digest"], a["state"]) for i, a in doc["assets"].items()]

    def upload(self, path: Path, name: str) -> Asset:
        doc = self._load()
        if any(a["name"] == name for a in doc["assets"].values()):
            raise PromotionError(f"asset {name} already exists")
        asset_id = str(doc["next"])
        doc["next"] += 1
        blob = self.root / f"blob-{asset_id}"
        if "upload_interrupted" in self.faults:
            # An interrupted upload leaves a partial, digest-less asset behind.
            data = Path(path).read_bytes()
            blob.write_bytes(data[: len(data) // 2])
            doc["assets"][asset_id] = {"name": name, "digest": None, "state": "starter"}
            self._save(doc)
            self._fault("upload_interrupted")
        shutil.copyfile(path, blob)
        doc["assets"][asset_id] = {"name": name, "digest": "sha256:" + sha256(blob), "state": "uploaded"}
        self._save(doc)
        if "upload_corrupted" in self.faults:
            self.faults.pop("upload_corrupted")
            with open(blob, "ab") as f:
                f.write(b"corruption")
        return Asset(asset_id, name, doc["assets"][asset_id]["digest"])

    def download(self, asset: Asset, dest: Path) -> None:
        self._fault(f"download:{asset.name}")
        shutil.copyfile(self.root / f"blob-{asset.id}", dest)

    def rename(self, asset: Asset, name: str) -> None:
        self._fault(f"rename:{asset.name}")
        doc = self._load()
        if any(a["name"] == name for i, a in doc["assets"].items() if i != asset.id):
            raise PromotionError(f"asset {name} already exists")
        doc["assets"][asset.id]["name"] = name
        self._save(doc)

    def delete(self, asset: Asset) -> None:
        doc = self._load()
        doc["assets"].pop(asset.id, None)
        (self.root / f"blob-{asset.id}").unlink(missing_ok=True)
        self._save(doc)

    def replace_production(self, path: Path) -> None:
        """Test hook: a daily run republishing production with --clobber."""
        for a in self.assets():
            if a.name == PRODUCTION_ASSET:
                self.delete(a)
        self.upload(path, PRODUCTION_ASSET)


class GitHubRelease:
    """The real `warehouse-latest` release, through the gh CLI."""

    def __init__(self, repo: str, tag: str = RELEASE_TAG, runner=subprocess.run):
        self.repo, self.tag, self.run = repo, tag, runner

    def _gh(self, *args, stdout=None) -> str:
        proc = self.run(["gh", *args], check=True, text=stdout is None,
                        stdout=stdout if stdout is not None else subprocess.PIPE)
        return proc.stdout if stdout is None else ""

    def assets(self) -> List[Asset]:
        doc = json.loads(self._gh("api", f"repos/{self.repo}/releases/tags/{self.tag}"))
        return [Asset(str(a["id"]), a["name"], a.get("digest"), a.get("state", "uploaded"))
                for a in doc["assets"]]

    def upload(self, path: Path, name: str) -> Asset:
        if Path(path).name != name:
            raise PromotionError("gh names an asset after its file; stage the file under its asset name")
        self._gh("release", "upload", self.tag, str(path), "--repo", self.repo)   # no --clobber
        return next(a for a in self.assets() if a.name == name)

    def download(self, asset: Asset, dest: Path) -> None:
        # Asset names are unique in a release and the digest is checked after.
        self._gh("release", "download", self.tag, "--repo", self.repo, "--pattern", asset.name,
                 "--output", str(dest), "--clobber")

    def rename(self, asset: Asset, name: str) -> None:
        self._gh("api", "-X", "PATCH", f"repos/{self.repo}/releases/assets/{asset.id}", "-f", f"name={name}")

    def delete(self, asset: Asset) -> None:
        self._gh("api", "-X", "DELETE", f"repos/{self.repo}/releases/assets/{asset.id}")


class LocalWorkflow:
    """Stands in for the daily workflow in dry-runs and tests."""

    def __init__(self, active_runs: int = 0):
        self.enabled, self.active_runs, self.log = True, active_runs, []

    def disable(self):
        self.enabled = False
        self.log.append("disable")

    def enable(self):
        self.enabled = True
        self.log.append("enable")

    def active(self) -> int:
        return self.active_runs


class GitHubWorkflow:
    def __init__(self, repo: str, workflow: str = WORKFLOW, runner=subprocess.run):
        self.repo, self.workflow, self.run = repo, workflow, runner

    def _gh(self, *args) -> str:
        return self.run(["gh", *args, "--repo", self.repo], check=True, text=True,
                        stdout=subprocess.PIPE).stdout

    def disable(self):
        self._gh("workflow", "disable", self.workflow)

    def enable(self):
        self._gh("workflow", "enable", self.workflow)

    def active(self) -> int:
        runs = json.loads(self._gh("run", "list", "--workflow", self.workflow, "--limit", "20",
                                   "--json", "status"))
        return sum(1 for r in runs if r["status"] in ACTIVE_RUN_STATES)


# --------------------------------------------------------------------------- promotion


def _find(release, name: str) -> Optional[Asset]:
    return next((a for a in release.assets() if a.name == name), None)


class Promotion:
    def __init__(self, spec: Spec, release, workflow, *, workdir: Path, manifest_path: Path,
                 expect_production_sha256: str, validator: Callable = validate_warehouse,
                 clock: Callable[[], str] = now, log: Callable[[str], None] = print,
                 evidence_dir: Optional[Path] = None):
        self.spec, self.release, self.workflow = spec, release, workflow
        self.evidence_dir = evidence_dir
        self.workdir, self.manifest_path = Path(workdir), Path(manifest_path)
        self.expected = expect_production_sha256.removeprefix("sha256:")
        self.validator, self.clock, self.say = validator, clock, log
        self.workdir.mkdir(parents=True, exist_ok=True)
        stamp = clock().replace(":", "").replace("-", "").replace("+0000", "Z")
        self.staged_name = f"warehouse-{spec.id}-staged.sqlite.gz"
        self.backup_name = f"warehouse-pre-{spec.id}-{stamp}.rollback.sqlite.gz"
        self.failed_name = f"warehouse-{spec.id}-failed-{stamp}.sqlite.gz"
        self.journal_path = self.workdir / "journal.json"
        self.journal: Dict[str, Any] = {"spec": spec.id, "steps": [], "backup_name": self.backup_name,
                                        "staged_name": self.staged_name, "failed_name": self.failed_name,
                                        "manifest_path": str(self.manifest_path)}

    def step(self, name: str, **info) -> None:
        self.journal["steps"].append({"step": name, "at": self.clock(), **info})
        self.journal.update(info)
        self.journal_path.write_text(json.dumps(self.journal, indent=2))
        self.say(f"[{len(self.journal['steps']):>2}] {name} {info if info else ''}")

    def run(self) -> Dict[str, Any]:
        # Authentic evidence first: without it nothing is disabled, downloaded or uploaded.
        self.payloads = load_payloads(self.spec, self.evidence_dir)
        self.step("evidence_verified", payloads=len(self.payloads))
        held = False
        try:
            self.workflow.disable()
            held = True
            self.step("workflow_disabled")
            if self.workflow.active():
                raise PromotionError("a daily run is queued or running; retry after it finishes")
            result = self._promote()
        except RollbackFailed:
            held = False   # stay disabled: the release needs a person
            self.step("rollback_failed_workflow_left_disabled")
            raise
        except BaseException as exc:
            self.step("aborted", error=f"{type(exc).__name__}: {exc}")
            if self.journal.get("published_attempted"):
                try:
                    self.rollback()
                except Exception as rb:
                    held = False
                    self.step("rollback_failed_workflow_left_disabled", error=str(rb))
                    raise RollbackFailed(str(rb)) from exc
            else:
                try:   # an interrupted upload can leave a partial staged asset
                    self._delete_staged()
                except Exception as cleanup:
                    self.step("staged_cleanup_failed", error=str(cleanup))
            raise
        finally:
            if held:
                self.workflow.enable()
                self.step("workflow_enabled")
        return result

    def _promote(self) -> Dict[str, Any]:
        spec, w = self.spec, self.workdir
        production = _find(self.release, PRODUCTION_ASSET)
        if production is None or production.digest != f"sha256:{self.expected}":
            raise PromotionError(f"production is {production.digest if production else 'missing'}, "
                                 f"not the reviewed sha256:{self.expected}")
        self.step("production_verified", production_id=production.id, production_sha256=self.expected)

        backup = w / "production.sqlite.gz"
        self.release.download(production, backup)
        if sha256(backup) != self.expected:
            raise PromotionError("downloaded production does not match its digest")
        self.step("backup_saved", backup_path=str(backup))

        base = w / "base.sqlite"
        gunzip(backup, base)
        manifest_before = self.manifest_path.read_bytes()
        (w / "manifest.before.json").write_bytes(manifest_before)
        current = json.loads(manifest_before)
        require(self.validator(base, current), spec.doc["expected_classification"]["before"],
                "production with the current manifest", spec)
        self.step("production_validated")

        started = self.clock()
        cand = w / "candidate.sqlite"
        report = build_candidate(base, cand, spec, self.payloads, observed_at=started)
        cand_gz = w / self.staged_name
        gzip_deterministic(cand, cand_gz)
        cand_sha = sha256(cand_gz)
        self.step("candidate_built", candidate_sha256=cand_sha, candidate_sqlite_sha256=sha256(cand),
                  build=report)

        # Validated with a real timestamp; the final stamp is re-validated before it is written.
        draft = resolve_manifest(current, spec, resolved_at=started, base_sha256=self.expected,
                                 candidate_sha256=cand_sha)
        require(self.validator(cand, json.loads(manifest_bytes(draft))),
                spec.doc["expected_classification"]["after"], "candidate with the resolved manifest", spec)
        self.step("candidate_validated")

        staged = self.release.upload(cand_gz, self.staged_name)
        self.step("staged_uploaded", staged_id=staged.id)
        staged = _find(self.release, self.staged_name)
        check = w / "staged.check.gz"
        self.release.download(staged, check)
        if staged.digest != f"sha256:{cand_sha}" or sha256(check) != cand_sha:
            raise PromotionError("the staged upload does not match the candidate")
        check.unlink()
        self.step("staged_verified")

        # Compare-and-swap: production must still be the asset the candidate was built on.
        if self.workflow.active():
            raise PromotionError("a daily run started during promotion")
        latest = _find(self.release, PRODUCTION_ASSET)
        if latest is None or (latest.id, latest.digest) != (production.id, production.digest):
            raise PromotionError("production changed after the candidate was built")
        self.step("production_unchanged")

        self.journal["published_attempted"] = True
        self.release.rename(latest, self.backup_name)
        self.step("production_renamed_to_backup", published_attempted=True)
        self.release.rename(staged, PRODUCTION_ASSET)
        published_at = self.clock()
        self.step("candidate_published", published_at=published_at)

        published = _find(self.release, PRODUCTION_ASSET)
        kept = _find(self.release, self.backup_name)
        check = w / "published.check.gz"
        self.release.download(published, check)
        if (published.digest != f"sha256:{cand_sha}" or sha256(check) != cand_sha
                or kept is None or kept.digest != f"sha256:{self.expected}"):
            raise PromotionError("the published release does not hold the candidate and the backup")
        check_db = w / "published.sqlite"
        gunzip(check, check_db)

        final = resolve_manifest(current, spec, resolved_at=published_at, base_sha256=self.expected,
                                 candidate_sha256=cand_sha)
        data = manifest_bytes(final)
        require(self.validator(check_db, json.loads(data)), spec.doc["expected_classification"]["after"],
                "published warehouse with the final manifest", spec)
        self.step("published_validated")

        write_atomically(self.manifest_path, data)
        self.step("manifest_written", manifest_sha256=hashlib.sha256(data).hexdigest())
        if self.manifest_path.read_bytes() != data:
            raise PromotionError("the manifest on disk is not the validated manifest")
        require(self.validator(check_db, json.loads(self.manifest_path.read_bytes())),
                spec.doc["expected_classification"]["after"], "published warehouse with the manifest on disk", spec)
        self.step("manifest_verified")
        record = {"spec": spec.id, "production_sha256": self.expected, "candidate_sha256": cand_sha,
                  "backup_asset": self.backup_name, "published_at": published_at,
                  "manifest_sha256": hashlib.sha256(data).hexdigest(), "build": report}
        (w / "promotion-record.json").write_text(json.dumps(record, indent=2))
        return record

    def _delete_staged(self) -> None:
        staged = _find(self.release, self.staged_name)
        if staged is not None:
            self.release.delete(staged)
            self.step("staged_deleted")

    def rollback(self) -> None:
        rollback(self.release, self.journal, log=self.say)
        self.step("rolled_back")


def rollback(release, journal: Dict[str, Any], *, log: Callable[[str], None] = print) -> None:
    """Put the original production asset back and restore the manifest."""
    expected = f"sha256:{journal['production_sha256']}"
    production, backup = _find(release, PRODUCTION_ASSET), _find(release, journal["backup_name"])
    promoted = f"sha256:{journal.get('candidate_sha256')}"
    if production is not None and production.digest not in (expected, promoted):
        raise RollbackFailed("production is neither the original nor the promoted asset: a later run "
                             "has published over it, and restoring the backup would discard that run")
    if production is not None and production.digest == expected:
        log("production already holds the original asset")
    else:
        if backup is None or backup.digest != expected:
            local = journal.get("backup_path")
            if not local or not Path(local).exists() or sha256(Path(local)) != journal["production_sha256"]:
                raise RollbackFailed("no verified copy of the original production asset")
            staged = Path(local).with_name(journal["backup_name"])
            shutil.copyfile(local, staged)
            backup = release.upload(staged, journal["backup_name"])
        if production is not None:
            release.rename(production, journal["failed_name"])
        release.rename(backup, PRODUCTION_ASSET)
    restored = _find(release, PRODUCTION_ASSET)
    if restored is None or restored.digest != expected:
        raise RollbackFailed("production does not hold the original asset after rollback")
    staged = _find(release, journal["staged_name"])
    if staged is not None:
        release.delete(staged)
    before = Path(journal["backup_path"]).with_name("manifest.before.json") if journal.get("backup_path") else None
    if before is not None and before.exists():
        write_atomically(Path(journal["manifest_path"]), before.read_bytes())
    log("rolled back: production is the original asset; manifest restored")


def verify_production(release, spec: Spec, workdir: Path) -> Dict[str, Any]:
    """After any later daily run: the published warehouse still holds every correction."""
    asset = _find(release, PRODUCTION_ASSET)
    gz, db = Path(workdir) / "verify.sqlite.gz", Path(workdir) / "verify.sqlite"
    release.download(asset, gz)
    if asset.digest != f"sha256:{sha256(gz)}":
        raise PromotionError("downloaded production does not match its digest")
    gunzip(gz, db)
    conn = _ro(db)
    try:
        lost = [k for k, a in spec.allowlist.items()
                if (conn.execute("SELECT source_hash FROM courtgeek_player_games WHERE game_id = ? AND athlete_id = ?",
                                 k).fetchone() or [None])[0] != a["after_hash"]]
    finally:
        conn.close()
    if lost:
        raise PromotionError(f"corrections missing from production: {lost}")
    return {"production_sha256": sha256(gz), "corrections_present": len(spec.allowlist)}


# --------------------------------------------------------------------------- CLI


def _targets(args):
    if args.local_release:
        return LocalRelease(args.local_release), LocalWorkflow()
    if not args.execute:
        raise SystemExit("refusing to touch GitHub without --execute (use --local-release DIR for a dry-run)")
    return GitHubRelease(args.repo), GitHubWorkflow(args.repo)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("promote", "rollback", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--repo", default="Bsmit3021/CourtGeek-")
        p.add_argument("--local-release", type=Path, help="a directory standing in for the release")
        p.add_argument("--execute", action="store_true", help="act on the real GitHub release")
        if name in ("promote", "verify"):
            p.add_argument("--spec", type=Path, required=True)
            p.add_argument("--workdir", type=Path, required=True)
        if name == "promote":
            p.add_argument("--expect-production-sha256", required=True)
            p.add_argument("--manifest", type=Path, default=MANIFEST)
            p.add_argument("--evidence", type=Path, default=None,
                           help="directory holding the archived payloads (default: the spec's directory)")
        if name == "rollback":
            p.add_argument("--journal", type=Path, required=True)
    args = parser.parse_args(argv)
    release, workflow = _targets(args)
    try:
        if args.command == "promote":
            record = Promotion(load_spec(args.spec), release, workflow, workdir=args.workdir,
                               manifest_path=args.manifest,
                               expect_production_sha256=args.expect_production_sha256,
                               evidence_dir=args.evidence).run()
            print(json.dumps(record, indent=2))
        elif args.command == "rollback":
            rollback(release, json.loads(args.journal.read_text()))
        else:
            print(json.dumps(verify_production(release, load_spec(args.spec), args.workdir), indent=2))
    except (PromotionError, RollbackFailed) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
