"""Step 8D.3C publisher: synthetic warehouse + a mocked `gh api` GitHub. Nothing reaches GitHub."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.scripts import research_warehouse_publish as pub
from backend.services.research import warehouse_release as wr
from backend.tests.test_warehouse_release import GEN, PASS, SRC, TIP, make_db

SHA = "a" * 40


class FakeGitHub:
    """Release REST endpoints as `gh api` would serve them; uploads get GitHub-computed digests."""

    def __init__(self, *, immutable=True, setting=True):
        self.setting, self.immutable_on_publish = setting, immutable
        self.releases, self.tags, self.calls, self.next = {}, set(), [], 1000
        self.fail_upload = self.corrupt_digest = self.drop_asset = None
        self.now = GEN + timedelta(minutes=10)

    def _rel(self, r):
        return {**{k: v for k, v in r.items() if not k.startswith("_")},
                "assets": [{k: v for k, v in a.items() if k != "_bytes"} for a in r.get("assets") or []]}

    def __call__(self, args):
        self.calls.append(args)
        method = args[args.index("--method") + 1]
        path = next(a for a in args if a.startswith("repos/"))
        if path.endswith("/immutable-releases"):
            if self.setting is None:
                raise wr.TransportError("gh api failed (1): HTTP 404 Not Found")
            return json.dumps({"enabled": self.setting, "enforced_by_owner": False}).encode()
        if "/git/ref/tags/" in path:
            if path.rsplit("/", 1)[1] in self.tags:
                return b"{}"
            raise wr.TransportError("gh api failed (1): HTTP 404 Not Found")
        if "/releases/tags/" in path:
            tag = path.rsplit("/", 1)[1]
            for r in self.releases.values():
                if r["tag_name"] == tag and not r["draft"]:
                    return json.dumps(self._rel(r)).encode()
            raise wr.TransportError("gh api failed (1): HTTP 404 Not Found")
        if path.startswith("repos/o/r/releases?"):
            body = [self._rel(r) for r in self.releases.values()]
            return ("\n".join(json.dumps(r) for r in body) if "--jq" in args else json.dumps(body)).encode()
        if "/assets/" in path and method == "GET":
            aid = int(path.rsplit("/", 1)[1])
            return next(a["_bytes"] for r in self.releases.values() for a in r["assets"] if a["id"] == aid)
        if path.endswith("/releases") and method == "POST":
            fields = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("repos/"))
            self.next += 1
            self.releases[self.next] = {"id": self.next, "tag_name": fields["tag_name"], "draft": True,
                                        "published_at": None, "immutable": False, "assets": []}
            return json.dumps(self._rel(self.releases[self.next])).encode()
        if "/assets?name=" in path and method == "POST":
            rid = int(path.split("/releases/")[1].split("/")[0])
            name = path.rsplit("=", 1)[1]
            if self.fail_upload == name:
                raise wr.TransportError("gh api failed (1): HTTP 502")
            if self.drop_asset == name:
                return b"{}"
            data = Path(args[args.index("--input") + 1]).read_bytes()
            self.next += 1
            digest = "sha256:" + ("0" * 64 if self.corrupt_digest == name else wr.sha256_bytes(data))
            asset = {"id": self.next, "name": name, "size": len(data), "state": "uploaded", "digest": digest,
                     "updated_at": wr.iso(self.now), "_bytes": data}
            self.releases[rid]["assets"].append(asset)
            return json.dumps({k: v for k, v in asset.items() if k != "_bytes"}).encode()
        if "/releases/" in path:
            rid = int(path.rsplit("/", 1)[1])
            if method == "GET":
                r = self.releases[rid]
                return json.dumps({**self._rel(r), "assets": [{k: v for k, v in a.items() if k != "_bytes"}
                                                              for a in r["assets"]]}).encode()
            if method == "PATCH":
                r = self.releases[rid]
                r.update(draft=False, published_at=wr.iso(self.now), immutable=self.immutable_on_publish)
                self.tags.add(r["tag_name"])
                return json.dumps(self._rel(r)).encode()
            if method == "DELETE":
                del self.releases[rid]
                return b""
        raise AssertionError(f"unexpected call {args}")

    def writes(self):
        return [c for c in self.calls if c[c.index("--method") + 1] != "GET"]


@pytest.fixture
def env(tmp_path):
    db = make_db(tmp_path / "w.sqlite")
    pkg = wr.package(db, tmp_path / "pkg", role="prospective_base", generated_at=GEN, parent_release=None,
                     source=SRC, validation=PASS)
    gh = FakeGitHub()
    p = wr.Publisher("o/r", gh, cache_dir=tmp_path / "verify", clock=lambda: GEN + timedelta(minutes=20))
    return {"db": db, "pkg": pkg, "gh": gh, "p": p, "tmp": tmp_path}


def refused(fn, reason):
    with pytest.raises(wr.PublishRefused) as e:
        fn()
    assert e.value.reason == reason, e.value
    return e.value


def test_dry_run_checks_and_writes_nothing(env):
    r = env["p"].publish(env["pkg"], target_commitish=SHA)
    assert r["status"] == "planned" and r["tag"] == env["pkg"]["tag"] and env["gh"].writes() == []
    assert r["assets"][wr.DB_ASSET]["sha256"] == json.loads(env["pkg"]["manifest"].read_text())["gzip_sha256"]


def test_publish_then_the_existing_resolver_accepts_it(env):
    r = env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False)
    assert r["status"] == "published" and r["verification"]["verified"] is True
    methods = [c[c.index("--method") + 1] for c in env["gh"].writes()]
    assert methods == ["POST", "POST", "POST", "PATCH"]                    # draft, 2 uploads, publish
    rel = next(iter(env["gh"].releases.values()))
    assert rel["immutable"] is True and rel["draft"] is False
    # compatibility: the consumer's own transport and resolver pick it up for a later tip-off
    res = wr.Resolver(wr.GitHubTransport("o/r", env["gh"]), env["tmp"] / "consumer", clock=lambda: TIP - timedelta(minutes=90))
    got = res.resolve_prospective(TIP)
    assert got.tag == env["pkg"]["tag"] and wr.sha256_file(got.path) == wr.sha256_file(env["db"])
    assert set(got.publication["asset_ids"]) == {wr.DB_ASSET, wr.MANIFEST_ASSET}
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False), "tag_exists")


@pytest.mark.parametrize("setting,reason", [(False, "repository_releases_not_immutable"),
                                            (None, "immutability_setting_unavailable")])
def test_immutability_setting_is_required(env, setting, reason):
    env["gh"].setting = setting
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False), reason)
    assert env["gh"].writes() == []


def test_existing_tag_release_or_draft_is_refused(env):
    tag = env["pkg"]["tag"]
    env["gh"].tags.add(tag)
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA), "tag_exists")
    env["gh"].tags.clear()
    env["gh"].releases[1] = {"id": 1, "tag_name": tag, "draft": True, "published_at": None, "immutable": False, "assets": []}
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA), "tag_exists")
    assert env["gh"].writes() == []


@pytest.mark.parametrize("fault,reason", [("fail_upload", "upload_failed"), ("corrupt_digest", "uploaded_asset_mismatch"),
                                          ("drop_asset", "incomplete_publication")])
def test_failed_or_incomplete_upload_deletes_the_draft_and_publishes_nothing(env, fault, reason):
    setattr(env["gh"], fault, wr.MANIFEST_ASSET)
    e = refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False), reason)
    assert "deleted" in e.detail and env["gh"].releases == {} and env["gh"].tags == set()
    assert not any(c[c.index("--method") + 1] == "PATCH" for c in env["gh"].calls)


def test_a_published_but_mutable_release_is_a_halt(env):
    env["gh"].immutable_on_publish = False
    e = refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False),
                "published_release_failed_verification")
    assert e.halt and "release_not_immutable" in e.detail


def test_tampered_local_package_is_refused_before_any_call(env):
    gz = env["pkg"]["gzip"]
    gz.write_bytes(gz.read_bytes()[:-1] + b"\x01")
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA), "package_gzip_mismatch")
    m = json.loads(env["pkg"]["manifest"].read_text())
    m["coverage"]["games"] = 999
    env["pkg"]["manifest"].write_text(json.dumps(m))
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA), "manifest_invalid")
    assert env["gh"].calls == []


def test_bad_commit_or_repository_refused(env):
    refused(lambda: env["p"].publish(env["pkg"], target_commitish="main", dry_run=False), "target_commitish_not_a_commit_sha")
    assert env["gh"].writes() == []
    with pytest.raises(ValueError):
        wr.Publisher("o/r; echo", env["gh"], cache_dir=env["tmp"])


def test_frozen_role_publishes_under_the_frozen_identity_only(env, tmp_path, monkeypatch):
    monkeypatch.setattr(wr, "FROZEN_SQLITE_SHA256", wr.sha256_file(env["db"]))
    frozen = wr.package(env["db"], tmp_path / "frozen", role="frozen_modeling", generated_at=GEN, parent_release=None,
                        source=SRC, validation=PASS)
    r = env["p"].publish(frozen, target_commitish=SHA, dry_run=False)
    assert r["tag"] == wr.FROZEN_TAG and r["verification"]["verified"]


# --------------------------------------------------------------------------- CLI


class StubValidator:
    manifest = {"reconciliation_exceptions": [{"game_id": 7, "status": "known_unresolved"},
                                              {"game_id": 8, "status": "resolved"}],
                "unavailable_games": [{"game_id": 9}]}


def test_cli_lists_open_exceptions_and_plans_without_publishing(env, monkeypatch, capsys):
    monkeypatch.setattr(pub.wt, "validate", lambda db, v: {"ok": True, "integrity_failures": []})
    out = env["tmp"] / "cli-pkg"
    code = pub.main(["--db", str(env["db"]), "--out", str(out), "--repo", "o/r", "--target-commitish", SHA,
                     "--generated-at", wr.iso(GEN)], runner=env["gh"], validator=StubValidator())
    r = json.loads(capsys.readouterr().out)
    assert code == 0 and r["status"] == "planned" and env["gh"].writes() == []
    m = json.loads((out / wr.MANIFEST_ASSET).read_text())
    assert m["validation"]["unreconciled_games"] == ["7"] and m["validation"]["quarantined_games"] == ["9"]


def test_cli_refuses_a_failed_validation(env, monkeypatch, capsys):
    monkeypatch.setattr(pub.wt, "validate", lambda db, v: {"ok": False, "integrity_failures": ["x"]})
    out = env["tmp"] / "cli-bad"
    code = pub.main(["--db", str(env["db"]), "--out", str(out), "--repo", "o/r", "--target-commitish", SHA, "--publish"],
                    runner=env["gh"], validator=StubValidator())
    r = json.loads(capsys.readouterr().out)
    assert (code, r["reason"]) == (pub.EXIT_REFUSED, "validation_failed") and not out.exists() and env["gh"].calls == []
