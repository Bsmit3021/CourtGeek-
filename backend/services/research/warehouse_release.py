"""Step 8D.3F-B4.2: immutable research warehouse releases. RESEARCH_ONLY, offline infrastructure.

Manifest, packaging, verification, a fail-closed resolver and a local content-addressed cache
for dated, never-overwritten GitHub Release assets (see docs/research/step8d3f/B4_WAREHOUSE_RELEASE.md).

Nothing here uploads. Network access goes through an injected `Transport`, so the logic is tested
with a mocked transport and synthetic SQLite files only. The production `warehouse-latest`
release is never a source: its tag matches neither the prospective nor the frozen naming.

Two roles never mix:
  * `frozen_modeling`: exactly one release, tag FROZEN_TAG, SQLite SHA-256 == FROZEN_SQLITE_SHA256
    (the 8B–8D.2 modeling warehouse). It is never chosen as a prospective base.
  * `prospective_base`: dated releases `research-warehouse-YYYYMMDDTHHMMZ-<sha12>`. A prospective
    manifest that carries the frozen SHA is refused.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence

SCHEMA = "research-warehouse-manifest-1"
REFERENCE_SCHEMA = "research-warehouse-reference-2"     # -1 + publication evidence (B4.3)
REFERENCE_SCHEMAS = ("research-warehouse-reference-1", REFERENCE_SCHEMA)
LABEL = "RESEARCH_ONLY"
ROLES = ("prospective_base", "frozen_modeling")
FROZEN_SQLITE_SHA256 = "8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa"
FROZEN_TAG = "research-warehouse-frozen-8d54345b"
PROSPECTIVE_TAG = re.compile(r"^research-warehouse-(\d{8}T\d{4}Z)-([0-9a-f]{12})$")
DB_ASSET = "warehouse.sqlite.gz"
MANIFEST_ASSET = "manifest.json"
#: Latest completed game must be at most this long before tip-off (B4 decision 5).
MAX_STALENESS = timedelta(hours=36)
REQUIRED = ("schema_version", "label", "release_tag", "role", "sqlite_sha256", "gzip_sha256", "sqlite_size_bytes",
            "gzip_size_bytes", "generated_at_utc", "parent_release", "source", "coverage", "validation",
            "manifest_sha256")


class ReleaseRefused(Exception):
    """Fail-closed refusal. `reason` is a stable machine code; `halt` marks possible tampering."""

    def __init__(self, reason: str, detail: str = "", *, halt: bool = False):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail, self.halt = reason, detail, halt


# --------------------------------------------------------------------------- primitives


def canonical(doc: Any) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(s: str) -> datetime:
    t = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"naive timestamp {s!r}")
    return t.astimezone(timezone.utc)


def manifest_sha256(m: Dict[str, Any]) -> str:
    return sha256_bytes(canonical({k: v for k, v in m.items() if k != "manifest_sha256"}).encode())


def prospective_tag(generated_at: datetime, sqlite_sha: str) -> str:
    return f"research-warehouse-{generated_at.astimezone(timezone.utc).strftime('%Y%m%dT%H%MZ')}-{sqlite_sha[:12]}"


def _ro(path: Path) -> sqlite3.Connection:
    """Immutable read-only open: SQLite never writes, not even a -wal or -shm file."""
    return sqlite3.connect(f"file:{Path(path).resolve()}?immutable=1", uri=True)


def sqlite_ok(path: Path) -> bool:
    try:
        with _ro(path) as c:
            return c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False


def coverage(path: Path) -> Dict[str, Any]:
    """Completed-game coverage measured from the file (the `games` table holds final games only)."""
    with _ro(path) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "games" not in tables:
            raise ReleaseRefused("warehouse_schema_invalid", "no games table")
        n, latest, fetched = c.execute("SELECT count(*), max(date_utc), max(fetched_at) FROM games").fetchone()
        seasons = [r[0] for r in c.execute("SELECT DISTINCT season FROM games ORDER BY season")]
        rows = pfetched = None
        if "courtgeek_player_games" in tables:
            rows, pfetched = c.execute("SELECT count(*), max(fetched_at) FROM courtgeek_player_games").fetchone()
    if not n:
        raise ReleaseRefused("warehouse_empty")
    return {"games": n, "latest_completed_game_utc": iso(parse_time(latest)), "latest_game_fetched_at": fetched,
            "player_rows": rows, "latest_player_fetched_at": pfetched, "seasons": seasons}


# --------------------------------------------------------------------------- manifest


def build_manifest(db: Path, gz_bytes: bytes, *, role: str, generated_at: datetime, parent_release: Optional[str],
                   source: Dict[str, Any], validation: Dict[str, Any]) -> Dict[str, Any]:
    """A manifest for a package that has passed validation. Never built for a failed validation."""
    if role not in ROLES:
        raise ReleaseRefused("role_invalid", role)
    if validation.get("status") != "pass":
        raise ReleaseRefused("validation_not_passed", canonical(validation))
    sha = sha256_file(db)
    if gzip.decompress(gz_bytes) != Path(db).read_bytes():
        raise ReleaseRefused("gzip_does_not_match_sqlite")
    if role == "frozen_modeling":
        if sha != FROZEN_SQLITE_SHA256:
            raise ReleaseRefused("frozen_sha_mismatch", sha)
        tag = FROZEN_TAG
    else:
        if sha == FROZEN_SQLITE_SHA256:
            raise ReleaseRefused("frozen_warehouse_is_not_a_prospective_base")
        tag = prospective_tag(generated_at, sha)
    m = {"schema_version": SCHEMA, "label": LABEL, "release_tag": tag, "role": role,
         "sqlite_sha256": sha, "gzip_sha256": sha256_bytes(gz_bytes),
         "sqlite_size_bytes": Path(db).stat().st_size, "gzip_size_bytes": len(gz_bytes),
         "generated_at_utc": iso(generated_at), "parent_release": parent_release,
         "source": dict(source), "coverage": coverage(db), "validation": dict(validation)}
    m["manifest_sha256"] = manifest_sha256(m)
    if verify_manifest(m):
        raise ReleaseRefused("manifest_invalid", canonical(verify_manifest(m)))
    return m


def verify_manifest(m: Dict[str, Any]) -> List[str]:
    """Structural and hash checks that need no data file. Empty list = valid."""
    errs = [f"missing:{k}" for k in REQUIRED if k not in m]
    if errs:
        return errs
    if m["schema_version"] != SCHEMA:
        errs.append("schema_version")
    if m["label"] != LABEL:
        errs.append("label")
    if m["manifest_sha256"] != manifest_sha256(m):
        errs.append("manifest_sha256")
    for k in ("sqlite_sha256", "gzip_sha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", str(m[k])):
            errs.append(f"{k}_format")
    if m["validation"].get("status") != "pass":
        errs.append("validation_not_passed")
    try:
        parse_time(m["generated_at_utc"])
        parse_time(m["coverage"]["latest_completed_game_utc"])
    except (ValueError, KeyError, TypeError, AttributeError):
        errs.append("timestamps")
    role, tag, sha = m["role"], m["release_tag"], m["sqlite_sha256"]
    if role == "frozen_modeling":
        if tag != FROZEN_TAG or sha != FROZEN_SQLITE_SHA256:
            errs.append("frozen_identity")
    elif role == "prospective_base":
        mt = PROSPECTIVE_TAG.match(str(tag))
        if not mt or mt.group(2) != sha[:12]:
            errs.append("tag_does_not_name_sqlite_sha")
        elif "timestamps" not in errs and mt.group(1) != parse_time(m["generated_at_utc"]).strftime("%Y%m%dT%H%MZ"):
            errs.append("tag_does_not_name_generation_time")
        if sha == FROZEN_SQLITE_SHA256:
            errs.append("frozen_warehouse_is_not_a_prospective_base")
    else:
        errs.append("role")
    return errs


def package(db: Path, out_dir: Path, **kw) -> Dict[str, Path]:
    """Write warehouse.sqlite.gz (deterministic: mtime 0) and manifest.json into a NEW directory. No upload."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as g:
        g.write(Path(db).read_bytes())
    gz = buf.getvalue()
    m = build_manifest(db, gz, **kw)
    (out_dir / DB_ASSET).write_bytes(gz)
    (out_dir / MANIFEST_ASSET).write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
    return {"dir": out_dir, "gzip": out_dir / DB_ASSET, "manifest": out_dir / MANIFEST_ASSET, "tag": m["release_tag"]}


# --------------------------------------------------------------------------- transport + resolver


class Transport(Protocol):
    """`list_releases()` -> [{"tag": str, "published_at": ISO, "immutable": bool,
    "assets": [{"name", "digest": "sha256:<hex>", "size", "updated_at": ISO}]}] (the GitHub release API fields);
    `fetch(tag, asset_name)` -> bytes. A real implementation wraps `gh release`; tests use a fake."""

    def list_releases(self) -> List[Dict[str, Any]]: ...

    def fetch(self, tag: str, name: str) -> bytes: ...


@dataclass(frozen=True)
class Resolved:
    tag: str
    path: Path
    manifest: Dict[str, Any]
    from_cache: bool
    checks: Dict[str, Any] = field(default_factory=dict)
    publication: Dict[str, Any] = field(default_factory=dict)

    def reference(self, topup: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """The exact-version block a future prediction record would carry (not wired into any schema yet)."""
        m = self.manifest
        ref = {"schema_version": REFERENCE_SCHEMA, "release_tag": self.tag, "role": m["role"],
               "manifest_sha256": m["manifest_sha256"], "sqlite_sha256": m["sqlite_sha256"],
               "gzip_sha256": m["gzip_sha256"], "generated_at_utc": m["generated_at_utc"],
               "parent_release": m["parent_release"],
               "latest_completed_game_utc": m["coverage"]["latest_completed_game_utc"],
               "quarantined_games": list(m["validation"].get("quarantined_games") or []),
               "unreconciled_games": list(m["validation"].get("unreconciled_games") or []),
               "publication": dict(self.publication),
               "topup": dict(topup) if topup else None}
        ref["reference_sha256"] = sha256_bytes(canonical(ref).encode())
        return ref


def reference_sealed(ref: Dict[str, Any]) -> bool:
    body = {k: v for k, v in ref.items() if k != "reference_sha256"}
    return ref.get("reference_sha256") == sha256_bytes(canonical(body).encode())


def publication_evidence(release: Dict[str, Any]) -> Dict[str, Any]:
    """When the release became readable, from the hosting platform's own metadata (never `generated_at`).

    available_at = the latest of the release's `published_at` and each required asset's `updated_at`:
    before that instant the content a consumer reads could still have changed.
    """
    assets = {a["name"]: a for a in release.get("assets") or []}
    stamps = {"release_published_at": release.get("published_at")}
    for name in (DB_ASSET, MANIFEST_ASSET):
        stamps[f"{name}:updated_at"] = (assets.get(name) or {}).get("updated_at")
    missing = sorted(k for k, v in stamps.items() if not v)
    if missing:
        raise ReleaseRefused("publication_evidence_missing", ",".join(missing))
    try:
        parsed = {k: parse_time(v) for k, v in stamps.items()}
    except ValueError as exc:
        raise ReleaseRefused("publication_evidence_invalid", str(exc)) from exc
    return {"source": "release_api_metadata", "immutable": release.get("immutable"),
            **{k: iso(v) for k, v in parsed.items()},
            "asset_digests": {n: (assets[n].get("digest")) for n in (DB_ASSET, MANIFEST_ASSET)},
            **({"asset_ids": {n: assets[n]["id"] for n in (DB_ASSET, MANIFEST_ASSET)}}
               if all(assets[n].get("id") is not None for n in (DB_ASSET, MANIFEST_ASSET)) else {}),
            "available_at_utc": iso(max(parsed.values()))}


def verify_reference(ref: Dict[str, Any], sqlite_path: Path) -> bool:
    """A stored reference still names this exact file (used when replaying or auditing a record)."""
    body = {k: v for k, v in ref.items() if k != "reference_sha256"}
    return (ref.get("schema_version") in REFERENCE_SCHEMAS
            and reference_sealed(ref)
            and sha256_file(sqlite_path) == ref.get("sqlite_sha256"))


class Resolver:
    """Download, verify and cache a release. Every failure raises ReleaseRefused; nothing falls back.

    `validator(path) -> {"status": "pass" | ...}` re-runs the project's warehouse checks locally
    (in production: validate_warehouse_integrity + the 8D.3D research validator).
    """

    def __init__(self, transport: Transport, cache_dir: Path, *,
                 validator: Optional[Callable[[Path], Dict[str, Any]]] = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 require_immutable: bool = True):
        self.t, self.cache, self.validator, self.clock = transport, Path(cache_dir), validator, clock
        #: Owner decision pending (repository immutable-releases setting). True = refuse a mutable release.
        self.require_immutable = require_immutable

    # ---- selection

    def _releases(self) -> Dict[str, Dict[str, Any]]:
        try:
            rel = self.t.list_releases()
        except Exception as exc:                       # network/auth failure: no release, no record
            raise ReleaseRefused("release_list_unavailable", str(exc)) from exc
        return {r["tag"]: r for r in rel}

    def resolve_prospective(self, tipoff: datetime, *, pinned_tag: Optional[str] = None) -> Resolved:
        """Newest dated prospective release generated before tip-off, or the pinned T−90 tag for T−30."""
        rel = self._releases()
        if pinned_tag is not None:
            if not PROSPECTIVE_TAG.match(pinned_tag):
                raise ReleaseRefused("pinned_tag_not_prospective", pinned_tag)
            tag = pinned_tag
        else:
            dated = sorted((PROSPECTIVE_TAG.match(t).group(1), t) for t in rel if PROSPECTIVE_TAG.match(t))
            dated = [(s, t) for s, t in dated
                     if datetime.strptime(s, "%Y%m%dT%H%MZ").replace(tzinfo=timezone.utc) < tipoff]
            if not dated:
                raise ReleaseRefused("no_prospective_release_before_tipoff")
            tag = dated[-1][1]                         # newest only: a bad newest release never falls back
        r = self._get(rel, tag, "prospective_base")
        gen = parse_time(r.manifest["generated_at_utc"])
        if not gen < tipoff or not gen < self.clock():
            raise ReleaseRefused("release_generated_after_use", r.manifest["generated_at_utc"], halt=True)
        avail = parse_time(r.publication["available_at_utc"])
        if not avail < tipoff or not avail < self.clock():
            raise ReleaseRefused("release_not_available_before_use", r.publication["available_at_utc"])
        latest = parse_time(r.manifest["coverage"]["latest_completed_game_utc"])
        if tipoff - latest > MAX_STALENESS:
            raise ReleaseRefused("release_stale", f"latest completed game {iso(latest)}; tip-off {iso(tipoff)}")
        return r

    def resolve_frozen(self) -> Resolved:
        return self._get(self._releases(), FROZEN_TAG, "frozen_modeling")

    # ---- verification

    def _get(self, rel: Dict[str, Dict[str, Any]], tag: str, role: str) -> Resolved:
        if tag not in rel:
            raise ReleaseRefused("release_missing", tag)
        assets = {a["name"]: a for a in rel[tag].get("assets") or []}
        for name in (DB_ASSET, MANIFEST_ASSET):
            if name not in assets:
                raise ReleaseRefused("asset_missing", f"{tag}/{name}")
        if rel[tag].get("draft"):
            raise ReleaseRefused("release_is_draft", tag)
        for name in (DB_ASSET, MANIFEST_ASSET):
            state = assets[name].get("state")
            if state is not None and state != "uploaded":
                raise ReleaseRefused("asset_not_uploaded", f"{tag}/{name}: {state}")
            if self.require_immutable and _digest(assets[name]) is None:
                raise ReleaseRefused("asset_digest_missing", f"{tag}/{name}")
        publication = publication_evidence(rel[tag])
        if self.require_immutable and publication["immutable"] is not True:
            raise ReleaseRefused("release_not_immutable", tag)
        mbytes = self._fetch(tag, MANIFEST_ASSET)
        if _digest(assets[MANIFEST_ASSET]) not in (None, sha256_bytes(mbytes)):
            raise ReleaseRefused("manifest_digest_mismatch", tag, halt=True)
        try:
            m = json.loads(mbytes)
        except ValueError as exc:
            raise ReleaseRefused("manifest_unreadable", tag, halt=True) from exc
        errs = verify_manifest(m) if isinstance(m, dict) else ["not_an_object"]
        if errs:
            raise ReleaseRefused("manifest_invalid", ",".join(errs), halt=True)
        if m["release_tag"] != tag or m["role"] != role:
            raise ReleaseRefused("manifest_identity_mismatch", f"{m['release_tag']}/{m['role']} != {tag}/{role}", halt=True)
        if _digest(assets[DB_ASSET]) != m["gzip_sha256"]:
            raise ReleaseRefused("asset_digest_mismatch", tag, halt=True)
        if assets[DB_ASSET].get("size") is not None and assets[DB_ASSET]["size"] != m["gzip_size_bytes"]:
            raise ReleaseRefused("asset_size_mismatch", tag, halt=True)
        if parse_time(publication["available_at_utc"]) < parse_time(m["generated_at_utc"]):
            raise ReleaseRefused("published_before_generated", tag, halt=True)

        entry = self.cache / m["sqlite_sha256"]
        db = entry / "warehouse.sqlite"
        from_cache = db.exists()
        if from_cache and sha256_file(db) != m["sqlite_sha256"]:
            _discard(entry)                            # corrupt cache entry: re-download once, never trust it
            from_cache = False
        if not from_cache:
            self._download(tag, m, entry)
        checks = self._local_checks(db, m)
        # The release must look exactly as it did when selected: an asset replaced, re-uploaded or a
        # release made mutable between listing and use is tampering, never a newer warehouse to use.
        if _fingerprint(self._releases().get(tag)) != _fingerprint(rel[tag]):
            raise ReleaseRefused("release_changed_during_use", tag, halt=True)
        return Resolved(tag=tag, path=db, manifest=m, from_cache=from_cache, checks=checks, publication=publication)

    def _fetch(self, tag: str, name: str) -> bytes:
        try:
            return self.t.fetch(tag, name)
        except Exception as exc:
            raise ReleaseRefused("download_failed", f"{tag}/{name}: {exc}") from exc

    def _download(self, tag: str, m: Dict[str, Any], entry: Path) -> None:
        gz = self._fetch(tag, DB_ASSET)
        if sha256_bytes(gz) != m["gzip_sha256"] or len(gz) != m["gzip_size_bytes"]:
            raise ReleaseRefused("gzip_sha_mismatch", tag, halt=True)
        try:
            raw = gzip.decompress(gz)
        except (OSError, EOFError) as exc:
            raise ReleaseRefused("gzip_corrupt", tag, halt=True) from exc
        if sha256_bytes(raw) != m["sqlite_sha256"] or len(raw) != m["sqlite_size_bytes"]:
            raise ReleaseRefused("sqlite_sha_mismatch", tag, halt=True)
        entry.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=entry, prefix=".partial-")
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.chmod(tmp, 0o444)
        os.replace(tmp, entry / "warehouse.sqlite")    # atomic: a partial file is never at the cache path
        (entry / MANIFEST_ASSET).write_text(canonical(m))

    def _local_checks(self, db: Path, m: Dict[str, Any]) -> Dict[str, Any]:
        if sha256_file(db) != m["sqlite_sha256"]:
            raise ReleaseRefused("sqlite_sha_mismatch", "cache", halt=True)
        if not sqlite_ok(db):
            raise ReleaseRefused("sqlite_integrity_failed", m["release_tag"], halt=True)
        cov = coverage(db)
        if cov != m["coverage"]:
            raise ReleaseRefused("coverage_mismatch", canonical({"file": cov, "manifest": m["coverage"]}), halt=True)
        out = {"sqlite_integrity": "ok", "coverage_matches_manifest": True}
        if self.validator is not None:
            v = self.validator(db)
            if (v or {}).get("status") != "pass":
                raise ReleaseRefused("local_validation_failed", canonical(v), halt=True)
            out["local_validation"] = v
        if sha256_file(db) != m["sqlite_sha256"]:         # nothing above may have touched the file
            raise ReleaseRefused("sqlite_changed_during_checks", halt=True)
        return out


def _fingerprint(release: Optional[Dict[str, Any]]) -> Optional[str]:
    if release is None:
        return None
    keep = ("id", "name", "digest", "size", "updated_at", "state")
    return canonical({"published_at": release.get("published_at"), "immutable": release.get("immutable"),
                      "draft": release.get("draft"),
                      "assets": sorted(({k: a.get(k) for k in keep} for a in release.get("assets") or []),
                                       key=lambda a: str(a["name"]))})


# --------------------------------------------------------------------------- real transport


class TransportError(Exception):
    pass


Runner = Callable[[List[str]], bytes]


def gh_runner(args: List[str]) -> bytes:
    """Run the authenticated GitHub CLI (GH_TOKEN in Actions, `gh auth` locally). Never prints the token."""
    p = subprocess.run(["gh", *args], capture_output=True, timeout=600, check=False)
    if p.returncode != 0:
        raise TransportError(f"gh {args[0]} failed ({p.returncode}): {p.stderr.decode(errors='replace')[:300]}")
    return p.stdout


class GitHubTransport:
    """Read-only GitHub Releases transport over `gh api` (no new dependency, existing authentication).

    `list_releases` maps the REST release fields the resolver verifies: published_at, immutable, draft,
    and per asset id, name, digest, size, updated_at and state. `fetch` downloads by the asset *id* seen
    in the latest listing, so a re-uploaded asset under the same name is never read silently.
    Only GET requests are issued; nothing is created, edited or uploaded.
    """

    def __init__(self, repo: str, runner: Runner = gh_runner):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError(f"invalid repository {repo!r}")
        self.repo, self.run = repo, runner
        self._ids: Dict[tuple, int] = {}

    def list_releases(self) -> List[Dict[str, Any]]:
        out = self.run(["api", "--method", "GET", "--paginate", f"repos/{self.repo}/releases?per_page=100",
                        "--jq", ".[]"])
        releases, ids = [], {}
        for line in out.decode().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            assets = [{"id": a.get("id"), "name": a.get("name"), "digest": a.get("digest"), "size": a.get("size"),
                       "updated_at": a.get("updated_at"), "state": a.get("state")} for a in r.get("assets") or []]
            for a in assets:
                ids[(r.get("tag_name"), a["name"])] = a["id"]
            releases.append({"tag": r.get("tag_name"), "published_at": r.get("published_at"),
                             "immutable": r.get("immutable"), "draft": bool(r.get("draft")), "assets": assets})
        self._ids = ids
        return releases

    def fetch(self, tag: str, name: str) -> bytes:
        asset_id = self._ids.get((tag, name))
        if not isinstance(asset_id, int):
            raise TransportError(f"asset {tag}/{name} not in the current listing")
        return self.run(["api", "--method", "GET", "-H", "Accept: application/octet-stream",
                         f"repos/{self.repo}/releases/assets/{asset_id}"])


def _digest(asset: Dict[str, Any]) -> Optional[str]:
    d = asset.get("digest")
    return d.split(":", 1)[1] if isinstance(d, str) and d.startswith("sha256:") else None


def _discard(entry: Path) -> None:
    for p in entry.glob("*"):
        os.chmod(p, 0o644)
        p.unlink()


# --------------------------------------------------------------------------- publisher (8D.3C)


class PublishRefused(ReleaseRefused):
    """Publication refused or incomplete. `halt=True` = a published release failed verification."""


def _gh_json(run: Runner, args: List[str]) -> Any:
    out = run(args)
    try:
        return json.loads(out.decode() or "null")
    except ValueError as exc:
        raise PublishRefused("github_response_unreadable", f"{args[:4]}: {exc}") from exc


def _not_found(exc: Exception) -> bool:
    return "404" in str(exc) or "Not Found" in str(exc)


class Publisher:
    """Publish one packaged release (`package()` output) as an immutable GitHub release.

    Order: verify the package locally -> repository immutable-releases setting is enabled -> the tag
    does not exist (release or git ref) -> create a DRAFT -> upload both assets -> check GitHub's
    digests/sizes/states -> publish -> re-read it through `GitHubTransport` + `Resolver` (download,
    hashes, immutability, publication evidence). A failure before publishing deletes the draft
    (drafts are not immutable and create no tag); a failure after publishing is a HALT, never a retry.
    `dry_run=True` (the default) stops after the read-only checks and writes nothing.

    Two CLI details are load-bearing and each has cost a failed publication:
      * `make_latest` is a STRING enum ("true"/"false"/"legacy") in the REST API, so it goes through
        `gh api -f`. `-F make_latest=false` sends a JSON boolean and GitHub rejects the whole request.
      * Assets go through `gh release upload`. `gh api --hostname uploads.github.com` is not a
        supported call -- the upload host is not an API host -- and fails at connect time.
    """

    def __init__(self, repo: str, runner: Runner = gh_runner, *, cache_dir: Path,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError(f"invalid repository {repo!r}")
        self.repo, self.run, self.cache_dir, self.clock = repo, runner, Path(cache_dir), clock

    # ---- read-only checks

    def local_package(self, pkg: Dict[str, Any]) -> Dict[str, Any]:
        try:
            m = json.loads(Path(pkg["manifest"]).read_text())
        except (OSError, ValueError, KeyError) as exc:
            raise PublishRefused("package_unreadable", str(exc)) from exc
        errs = verify_manifest(m) if isinstance(m, dict) else ["not_an_object"]
        if errs:
            raise PublishRefused("manifest_invalid", ",".join(errs))
        gz = Path(pkg["gzip"]).read_bytes()
        if sha256_bytes(gz) != m["gzip_sha256"] or len(gz) != m["gzip_size_bytes"]:
            raise PublishRefused("package_gzip_mismatch", str(pkg["gzip"]))
        raw = gzip.decompress(gz)
        if sha256_bytes(raw) != m["sqlite_sha256"] or len(raw) != m["sqlite_size_bytes"]:
            raise PublishRefused("package_sqlite_mismatch", str(pkg["gzip"]))
        if pkg.get("tag") not in (None, m["release_tag"]):
            raise PublishRefused("package_tag_mismatch", f"{pkg.get('tag')} != {m['release_tag']}")
        # `gh release upload` names each asset after the file on disk, so a mis-named package file would
        # publish under a name no consumer looks for. Refused here, before anything is created.
        for name, key in ((DB_ASSET, "gzip"), (MANIFEST_ASSET, "manifest")):
            if Path(pkg[key]).name != name:
                raise PublishRefused("package_filename_mismatch", f"{Path(pkg[key]).name} != {name}")
        return m

    def immutability_enabled(self) -> bool:
        try:
            s = _gh_json(self.run, ["api", "--method", "GET", f"repos/{self.repo}/immutable-releases"])
        except TransportError as exc:
            raise PublishRefused("immutability_setting_unavailable", str(exc)) from exc
        return isinstance(s, dict) and s.get("enabled") is True

    def tag_free(self, tag: str) -> None:
        for path, what in ((f"repos/{self.repo}/releases/tags/{tag}", "release"),
                           (f"repos/{self.repo}/git/ref/tags/{tag}", "git tag")):
            try:
                self.run(["api", "--method", "GET", path])
            except TransportError as exc:
                if _not_found(exc):
                    continue
                raise PublishRefused("github_unavailable", f"{what} lookup: {exc}") from exc
            raise PublishRefused("tag_exists", f"{what} {tag} already exists")
        drafts = [r for r in _gh_json(self.run, ["api", "--method", "GET", "--paginate",
                                                  f"repos/{self.repo}/releases?per_page=100"]) or []
                  if r.get("tag_name") == tag]
        if drafts:
            raise PublishRefused("tag_exists", f"a draft release already names {tag}")

    # ---- publication

    def publish(self, pkg: Dict[str, Any], *, target_commitish: str, dry_run: bool = True) -> Dict[str, Any]:
        m = self.local_package(pkg)
        tag, role = m["release_tag"], m["role"]
        if not self.immutability_enabled():
            raise PublishRefused("repository_releases_not_immutable", self.repo)
        self.tag_free(tag)
        plan = {"repo": self.repo, "tag": tag, "role": role, "target_commitish": target_commitish,
                "assets": {DB_ASSET: {"sha256": m["gzip_sha256"], "size": m["gzip_size_bytes"]},
                           MANIFEST_ASSET: {"sha256": sha256_file(Path(pkg["manifest"])),
                                            "size": Path(pkg["manifest"]).stat().st_size}}}
        if dry_run:
            return {"status": "planned", **plan}
        if not re.fullmatch(r"[0-9a-f]{40}", target_commitish):
            raise PublishRefused("target_commitish_not_a_commit_sha", target_commitish)
        draft = _gh_json(self.run, ["api", "--method", "POST", f"repos/{self.repo}/releases",
                                    "-f", f"tag_name={tag}", "-f", f"target_commitish={target_commitish}",
                                    "-f", f"name={tag}", "-f", "body=RESEARCH_ONLY warehouse release. Never edited.",
                                    "-F", "draft=true", "-F", "prerelease=false", "-f", "make_latest=false"])
        rid = draft.get("id") if isinstance(draft, dict) else None
        if not isinstance(rid, int):
            raise PublishRefused("draft_not_created", str(draft)[:200])
        try:
            # `gh release upload`, never `gh api --hostname uploads.github.com`: the upload host is not an
            # API host and `gh api` cannot stream a release asset to it. Each asset is named from its file's
            # basename, which `local_package` has already pinned to DB_ASSET / MANIFEST_ASSET. No --clobber,
            # ever: an asset already under that name must fail the upload, not be overwritten.
            for path in (pkg["gzip"], pkg["manifest"]):
                self.run(["release", "upload", tag, str(path), "--repo", self.repo])
            got = _gh_json(self.run, ["api", "--method", "GET", f"repos/{self.repo}/releases/{rid}"])
            assets = {a.get("name"): a for a in (got or {}).get("assets") or []}
            if set(assets) != {DB_ASSET, MANIFEST_ASSET}:
                raise PublishRefused("incomplete_publication", f"draft assets {sorted(assets)}")
            for name, want in plan["assets"].items():
                a = assets[name]
                if a.get("state") != "uploaded" or a.get("size") != want["size"] or _digest(a) != want["sha256"]:
                    raise PublishRefused("uploaded_asset_mismatch", f"{name}: {a.get('state')} {a.get('digest')}")
        except (PublishRefused, TransportError) as exc:
            try:
                self.run(["api", "--method", "DELETE", f"repos/{self.repo}/releases/{rid}"])
                cleaned = True
            except TransportError:
                cleaned = False
            reason = exc.reason if isinstance(exc, PublishRefused) else "upload_failed"
            raise PublishRefused(reason, f"{exc}; draft {rid} {'deleted' if cleaned else 'NOT deleted'}") from exc
        self.run(["api", "--method", "PATCH", f"repos/{self.repo}/releases/{rid}", "-F", "draft=false"])
        return {"status": "published", "release_id": rid, **plan, "verification": self.verify_published(tag, role)}

    def verify_published(self, tag: str, role: str) -> Dict[str, Any]:
        """The consumer's own path: list, immutability, publication evidence, download, every hash, coverage."""
        try:
            r = Resolver(GitHubTransport(self.repo, self.run), self.cache_dir, clock=self.clock)
            got = r._get(r._releases(), tag, role)
        except ReleaseRefused as exc:
            raise PublishRefused("published_release_failed_verification", f"{exc.reason}: {exc.detail}", halt=True) from exc
        return {"verified": True, "publication": got.publication, "sqlite_sha256": got.manifest["sqlite_sha256"]}
