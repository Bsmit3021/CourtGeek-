"""Step 8D.3F-B4.2 warehouse releases: offline, deterministic, synthetic SQLite and a fake transport only."""
from __future__ import annotations

import gzip
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.services.research import warehouse_release as wr

GEN = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
TIP = datetime(2026, 12, 2, 0, 30, tzinfo=timezone.utc)
SRC = {"workflow_run_id": 1, "commit": "abc", "builder": "synthetic", "production_asset_digest": None}
PASS = {"status": "pass", "validate_warehouse_integrity": "pass", "quarantined_games": ["g9"], "unreconciled_games": []}


def make_db(path: Path, games=(("g1", "2026-11-30T00:30:00Z"), ("g2", "2026-12-01T01:00:00Z")), players=3) -> Path:
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE games (game_id TEXT PRIMARY KEY, season INTEGER, date_utc TEXT, fetched_at TEXT)")
    c.execute("CREATE TABLE courtgeek_player_games (id INTEGER PRIMARY KEY, game_id TEXT, fetched_at TEXT)")
    c.executemany("INSERT INTO games VALUES (?, 2027, ?, '2026-12-01T08:00:00Z')", games)
    c.executemany("INSERT INTO courtgeek_player_games (game_id, fetched_at) VALUES ('g2', '2026-12-01T08:05:00Z')",
                  [()] * players)
    c.commit()
    c.execute("PRAGMA journal_mode=DELETE")
    c.close()
    return path


class FakeTransport:
    def __init__(self):
        self.releases, self.blobs, self.fetches, self.fail = {}, {}, [], set()

    def add(self, pkg, *, tag=None, digest_override=None, drop=None, published_at=None, immutable=True):
        m = json.loads(pkg["manifest"].read_text())
        pub = published_at or wr.iso(wr.parse_time(m["generated_at_utc"]) + timedelta(minutes=5))
        tag = tag or pkg["tag"]
        assets = []
        for name, p in ((wr.DB_ASSET, pkg["gzip"]), (wr.MANIFEST_ASSET, pkg["manifest"])):
            if name == drop:
                continue
            b = p.read_bytes()
            self.blobs[(tag, name)] = b
            assets.append({"name": name, "size": len(b), "updated_at": pub,
                           "digest": "sha256:" + ((digest_override or {}).get(name) or wr.sha256_bytes(b))})
        self.releases[tag] = {"tag": tag, "assets": assets, "published_at": pub, "immutable": immutable}
        return tag

    def list_releases(self):
        if "list" in self.fail:
            raise ConnectionError("offline")
        return list(self.releases.values())

    def fetch(self, tag, name):
        self.fetches.append((tag, name))
        if name in self.fail:
            raise ConnectionError("download failed")
        return self.blobs[(tag, name)]


@pytest.fixture
def env(tmp_path):
    db = make_db(tmp_path / "w.sqlite")
    pkg = wr.package(db, tmp_path / "pkg", role="prospective_base", generated_at=GEN, parent_release=None,
                     source=SRC, validation=PASS)
    t = FakeTransport()
    t.add(pkg)
    r = wr.Resolver(t, tmp_path / "cache", clock=lambda: TIP - timedelta(minutes=90))
    return {"db": db, "pkg": pkg, "t": t, "r": r, "tmp": tmp_path}


def refused(fn, reason):
    with pytest.raises(wr.ReleaseRefused) as e:
        fn()
    assert e.value.reason == reason, e.value
    return e.value


class TestManifest:
    def test_fields_and_hashes(self, env):
        m = json.loads(env["pkg"]["manifest"].read_text())
        assert m["schema_version"] == "research-warehouse-manifest-1" and m["role"] == "prospective_base"
        assert m["sqlite_sha256"] == wr.sha256_file(env["db"])
        assert m["gzip_sha256"] == wr.sha256_file(env["pkg"]["gzip"])
        assert m["release_tag"] == f"research-warehouse-20261201T0930Z-{m['sqlite_sha256'][:12]}"
        assert m["coverage"] == {"games": 2, "latest_completed_game_utc": "2026-12-01T01:00:00Z",
                                 "latest_game_fetched_at": "2026-12-01T08:00:00Z", "player_rows": 3,
                                 "latest_player_fetched_at": "2026-12-01T08:05:00Z", "seasons": [2027]}
        assert m["generated_at_utc"] == "2026-12-01T09:30:00Z" and m["parent_release"] is None
        assert wr.verify_manifest(m) == []

    def test_deterministic_package(self, env, tmp_path):
        again = wr.package(env["db"], tmp_path / "pkg2", role="prospective_base", generated_at=GEN,
                           parent_release=None, source=SRC, validation=PASS)
        assert again["gzip"].read_bytes() == env["pkg"]["gzip"].read_bytes()
        assert again["manifest"].read_text() == env["pkg"]["manifest"].read_text()
        with pytest.raises(FileExistsError):             # never overwrites a package directory
            wr.package(env["db"], tmp_path / "pkg2", role="prospective_base", generated_at=GEN,
                       parent_release=None, source=SRC, validation=PASS)

    def test_parent_release_chain(self, env, tmp_path):
        db2 = make_db(tmp_path / "w2.sqlite", games=(("g1", "2026-11-30T00:30:00Z"), ("g2", "2026-12-01T01:00:00Z"),
                                                     ("g3", "2026-12-02T01:00:00Z")))
        p2 = wr.package(db2, tmp_path / "p2", role="prospective_base", generated_at=GEN + timedelta(days=1),
                        parent_release=env["pkg"]["tag"], source=SRC, validation=PASS)
        m2 = json.loads(p2["manifest"].read_text())
        assert m2["parent_release"] == env["pkg"]["tag"] and p2["tag"] != env["pkg"]["tag"]

    def test_tampering_and_failed_validation(self, env):
        m = json.loads(env["pkg"]["manifest"].read_text())
        for k, v in (("coverage", {**m["coverage"], "games": 99}), ("role", "frozen_modeling"),
                     ("release_tag", "research-warehouse-20261201T0930Z-000000000000")):
            assert "manifest_sha256" in wr.verify_manifest({**m, k: v})
        bad = {**m, "release_tag": "research-warehouse-20261201T0930Z-000000000000"}
        bad["manifest_sha256"] = wr.manifest_sha256(bad)
        assert wr.verify_manifest(bad) == ["tag_does_not_name_sqlite_sha"]
        assert "missing:validation" in wr.verify_manifest({k: v for k, v in m.items() if k != "validation"})
        refused(lambda: wr.build_manifest(env["db"], env["pkg"]["gzip"].read_bytes(), role="prospective_base",
                                          generated_at=GEN, parent_release=None, source=SRC,
                                          validation={"status": "fail"}), "validation_not_passed")
        refused(lambda: wr.build_manifest(env["db"], gzip.compress(b"other"), role="prospective_base",
                                          generated_at=GEN, parent_release=None, source=SRC, validation=PASS),
                "gzip_does_not_match_sqlite")


class TestFrozenSeparation:
    def test_frozen_role_needs_exact_sha_and_tag(self, env, tmp_path, monkeypatch):
        refused(lambda: wr.package(env["db"], tmp_path / "f", role="frozen_modeling", generated_at=GEN,
                                   parent_release=None, source=SRC, validation=PASS), "frozen_sha_mismatch")
        monkeypatch.setattr(wr, "FROZEN_SQLITE_SHA256", wr.sha256_file(env["db"]))
        f = wr.package(env["db"], tmp_path / "f2", role="frozen_modeling", generated_at=GEN, parent_release=None,
                       source=SRC, validation=PASS)
        assert f["tag"] == wr.FROZEN_TAG
        refused(lambda: wr.package(env["db"], tmp_path / "f3", role="prospective_base", generated_at=GEN,
                                   parent_release=None, source=SRC, validation=PASS),
                "frozen_warehouse_is_not_a_prospective_base")
        t = FakeTransport()
        t.add(f)
        r = wr.Resolver(t, tmp_path / "c", clock=lambda: TIP)
        assert r.resolve_frozen().manifest["role"] == "frozen_modeling"
        refused(lambda: r.resolve_prospective(TIP), "no_prospective_release_before_tipoff")
        refused(lambda: r.resolve_prospective(TIP, pinned_tag=wr.FROZEN_TAG), "pinned_tag_not_prospective")

    def test_prospective_resolver_never_returns_frozen_or_latest(self, env):
        env["t"].releases["warehouse-latest"] = {"tag": "warehouse-latest", "assets": []}
        env["t"].releases[wr.FROZEN_TAG] = {"tag": wr.FROZEN_TAG, "assets": []}
        assert env["r"].resolve_prospective(TIP).tag == env["pkg"]["tag"]
        assert all(t == env["pkg"]["tag"] for t, _ in env["t"].fetches)
        refused(env["r"].resolve_frozen, "asset_missing")

    def test_real_frozen_constants(self):
        assert wr.FROZEN_SQLITE_SHA256 == "8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa"
        assert not wr.PROSPECTIVE_TAG.match(wr.FROZEN_TAG) and not wr.PROSPECTIVE_TAG.match("warehouse-latest")


class TestResolver:
    def test_resolves_verifies_and_caches(self, env):
        r = env["r"].resolve_prospective(TIP)
        assert not r.from_cache and r.checks["sqlite_integrity"] == "ok" and r.checks["coverage_matches_manifest"]
        assert wr.sha256_file(r.path) == r.manifest["sqlite_sha256"] and not os.access(r.path, os.W_OK)
        assert not list(r.path.parent.glob(".partial-*")) and not list(r.path.parent.glob("*-wal"))
        n = len(env["t"].fetches)
        again = env["r"].resolve_prospective(TIP)
        assert again.from_cache and (wr.DB_ASSET not in [x for _, x in env["t"].fetches[n:]])
        assert wr.sha256_file(again.path) == r.manifest["sqlite_sha256"]

    def test_corrupt_cache_is_discarded_and_redownloaded(self, env):
        p = env["r"].resolve_prospective(TIP).path
        os.chmod(p, 0o644)
        p.write_bytes(b"corrupt")
        r = env["r"].resolve_prospective(TIP)
        assert not r.from_cache and wr.sha256_file(r.path) == r.manifest["sqlite_sha256"]

    def test_newest_before_tipoff_and_no_fallback(self, env, tmp_path):
        db2 = make_db(tmp_path / "n.sqlite", games=(("g2", "2026-12-01T01:00:00Z"), ("g4", "2026-12-01T02:00:00Z")))
        late = wr.package(db2, tmp_path / "late", role="prospective_base", generated_at=TIP + timedelta(hours=1),
                          parent_release=env["pkg"]["tag"], source=SRC, validation=PASS)
        env["t"].add(late)
        assert env["r"].resolve_prospective(TIP).tag == env["pkg"]["tag"]       # after tip-off: never chosen
        newer = wr.package(db2, tmp_path / "newer", role="prospective_base", generated_at=GEN + timedelta(hours=2),
                           parent_release=env["pkg"]["tag"], source=SRC, validation=PASS)
        env["t"].add(newer, digest_override={wr.DB_ASSET: "0" * 64})
        e = refused(lambda: env["r"].resolve_prospective(TIP), "asset_digest_mismatch")
        assert e.halt                                    # a bad newest release halts; no silent fallback

    @pytest.mark.parametrize("case,reason,halt", [
        ("no_list", "release_list_unavailable", False), ("no_gzip_asset", "asset_missing", False),
        ("no_manifest_asset", "asset_missing", False), ("download", "download_failed", False),
        ("gzip_bytes", "gzip_sha_mismatch", True), ("manifest_bytes", "manifest_digest_mismatch", True),
        ("manifest_json", "manifest_unreadable", True), ("manifest_edit", "manifest_invalid", True)])
    def test_fail_closed(self, env, case, reason, halt):
        t, tag = env["t"], env["pkg"]["tag"]
        if case == "no_list":
            t.fail.add("list")
        elif case == "no_gzip_asset":
            t.add(env["pkg"], drop=wr.DB_ASSET)
        elif case == "no_manifest_asset":
            t.add(env["pkg"], drop=wr.MANIFEST_ASSET)
        elif case == "download":
            t.fail.add(wr.DB_ASSET)
        elif case == "gzip_bytes":
            t.blobs[(tag, wr.DB_ASSET)] = gzip.compress(b"x")
        elif case == "manifest_bytes":
            t.blobs[(tag, wr.MANIFEST_ASSET)] += b" "
        elif case in ("manifest_json", "manifest_edit"):
            b = b"{not json" if case == "manifest_json" else json.dumps(
                {**json.loads(env["pkg"]["manifest"].read_text()), "parent_release": "x"}).encode()
            t.blobs[(tag, wr.MANIFEST_ASSET)] = b
            t.releases[tag]["assets"][1]["digest"] = "sha256:" + wr.sha256_bytes(b)
        e = refused(lambda: env["r"].resolve_prospective(TIP), reason)
        assert e.halt is halt
        assert not list((env["tmp"] / "cache").rglob("warehouse.sqlite"))

    def test_corrupt_sqlite_inside_valid_hashes(self, env, tmp_path):
        bad = tmp_path / "bad.sqlite"
        make_db(bad)
        raw = bytearray(bad.read_bytes())
        for off in range(4096, len(raw), 4096):             # break every b-tree page header after page 1
            raw[off: off + 8] = b"\xff" * 8
        bad.write_bytes(bytes(raw))
        gz = gzip.compress(bytes(raw), mtime=0)
        m = json.loads(env["pkg"]["manifest"].read_text())
        sha = wr.sha256_bytes(bytes(raw))
        m.update(sqlite_sha256=sha, gzip_sha256=wr.sha256_bytes(gz), sqlite_size_bytes=len(raw), gzip_size_bytes=len(gz),
                 release_tag=wr.prospective_tag(GEN, sha))
        m["manifest_sha256"] = wr.manifest_sha256(m)
        d = tmp_path / "badpkg"
        d.mkdir()
        (d / wr.DB_ASSET).write_bytes(gz)
        (d / wr.MANIFEST_ASSET).write_text(json.dumps(m))
        t = FakeTransport()
        t.add({"tag": m["release_tag"], "gzip": d / wr.DB_ASSET, "manifest": d / wr.MANIFEST_ASSET})
        r = wr.Resolver(t, tmp_path / "c", clock=lambda: TIP)
        with pytest.raises(wr.ReleaseRefused) as e:
            r.resolve_prospective(TIP)
        assert e.value.reason in ("sqlite_integrity_failed", "coverage_mismatch") and e.value.halt

    def test_coverage_must_match_manifest(self, env, tmp_path):
        other = make_db(tmp_path / "o.sqlite", players=4)
        gz = gzip.compress(other.read_bytes(), mtime=0)
        m = json.loads(env["pkg"]["manifest"].read_text())         # keeps the OLD coverage (3 player rows)
        sha = wr.sha256_file(other)
        m.update(sqlite_sha256=sha, gzip_sha256=wr.sha256_bytes(gz), sqlite_size_bytes=other.stat().st_size,
                 gzip_size_bytes=len(gz), release_tag=wr.prospective_tag(GEN, sha))
        m["manifest_sha256"] = wr.manifest_sha256(m)
        d = tmp_path / "cov"
        d.mkdir()
        (d / wr.DB_ASSET).write_bytes(gz)
        (d / wr.MANIFEST_ASSET).write_text(json.dumps(m))
        t = FakeTransport()
        t.add({"tag": m["release_tag"], "gzip": d / wr.DB_ASSET, "manifest": d / wr.MANIFEST_ASSET})
        refused(lambda: wr.Resolver(t, tmp_path / "c", clock=lambda: TIP).resolve_prospective(TIP), "coverage_mismatch")

    def test_stale_and_generated_after_use(self, env):
        refused(lambda: env["r"].resolve_prospective(TIP + timedelta(hours=40)), "release_stale")
        r = wr.Resolver(env["t"], env["tmp"] / "cache", clock=lambda: GEN - timedelta(minutes=1))
        assert refused(lambda: r.resolve_prospective(TIP), "release_generated_after_use").halt

    def test_local_validator_gate(self, env):
        seen = []
        ok = wr.Resolver(env["t"], env["tmp"] / "cache", clock=lambda: TIP,
                         validator=lambda p: seen.append(p) or {"status": "pass", "checks": 24})
        assert ok.resolve_prospective(TIP).checks["local_validation"]["checks"] == 24 and seen
        bad = wr.Resolver(env["t"], env["tmp"] / "cache", clock=lambda: TIP, validator=lambda p: {"status": "fail"})
        assert refused(lambda: bad.resolve_prospective(TIP), "local_validation_failed").halt

    def test_t30_pins_t90_release(self, env, tmp_path):
        t90 = env["r"].resolve_prospective(TIP)
        db2 = make_db(tmp_path / "x.sqlite", games=(("g2", "2026-12-01T01:00:00Z"), ("g5", "2026-12-01T03:00:00Z")))
        env["t"].add(wr.package(db2, tmp_path / "x", role="prospective_base", generated_at=GEN + timedelta(hours=3),
                                parent_release=t90.tag, source=SRC, validation=PASS))
        assert env["r"].resolve_prospective(TIP).tag != t90.tag
        assert env["r"].resolve_prospective(TIP, pinned_tag=t90.tag).tag == t90.tag
        refused(lambda: env["r"].resolve_prospective(TIP, pinned_tag="research-warehouse-20261201T0000Z-aaaaaaaaaaaa"),
                "release_missing")


class TestRecordReference:
    def test_reference_names_exact_file(self, env, tmp_path):
        r = env["r"].resolve_prospective(TIP)
        ref = r.reference(topup={"base_sha256": r.manifest["sqlite_sha256"], "temp_sha256": "t", "topup_record_sha256": "u"})
        assert ref["schema_version"] == "research-warehouse-reference-2" and ref["release_tag"] == r.tag
        assert ref["publication"]["available_at_utc"] == "2026-12-01T09:35:00Z"
        assert ref["quarantined_games"] == ["g9"] and ref["latest_completed_game_utc"] == "2026-12-01T01:00:00Z"
        assert wr.verify_reference(ref, r.path)
        assert ref == env["r"].resolve_prospective(TIP).reference(topup=ref["topup"])     # deterministic
        assert not wr.verify_reference({**ref, "release_tag": "x"}, r.path)
        assert not wr.verify_reference(ref, make_db(tmp_path / "z.sqlite", players=9))

    def test_historical_records_untouched(self):
        from backend.services.research import pregame_inference as pi
        assert pi.RECORD_SCHEMA == "pregame-prediction-5"
        assert pi.LEGACY_SCHEMAS == ("pregame-prediction-1", "pregame-prediction-2", "pregame-prediction-3",
                                     "pregame-prediction-4")
