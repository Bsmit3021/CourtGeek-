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


def _method(call):
    """What a recorded runner call does: an HTTP method for `gh api`, or "upload" for `gh release upload`."""
    return "upload" if call[:2] == ["release", "upload"] else call[call.index("--method") + 1]


class FakeGitHub:
    """`gh api` release endpoints plus `gh release upload`; uploads get GitHub-computed digests.

    Both CLI surfaces are modelled because the publisher uses both, and the real ones disagree about
    types and hosts in ways that only show up against a live GitHub -- see `_api` for `make_latest`
    and `_upload` for the upload host.
    """

    def __init__(self, *, immutable=True, setting=True):
        self.setting, self.immutable_on_publish = setting, immutable
        self.releases, self.tags, self.calls, self.next = {}, set(), [], 1000
        self.fail_upload = self.corrupt_digest = self.drop_asset = None
        self.now = GEN + timedelta(minutes=10)

    def _rel(self, r):
        return {**{k: v for k, v in r.items() if not k.startswith("_")},
                "assets": [{k: v for k, v in a.items() if k != "_bytes"} for a in r.get("assets") or []]}

    def _upload(self, args):
        """`gh release upload <tag> <file>... --repo <repo>`. The asset is named from the basename."""
        assert "--clobber" not in args, "the publisher must never overwrite a published asset"
        assert "--hostname" not in args, "uploads.github.com is not an API host"
        assert args[args.index("--repo") + 1] == "o/r", args
        tag, rest, paths = args[2], args[3:], []
        i = 0
        while i < len(rest):                                    # positional files; skip flags and their values
            if rest[i].startswith("-"):
                i += 2 if rest[i] == "--repo" else 1
            else:
                paths.append(rest[i])
                i += 1
        rid = next((r["id"] for r in self.releases.values() if r["tag_name"] == tag), None)
        if rid is None:                                         # gh resolves drafts by tag too
            raise wr.TransportError("gh release failed (1): release not found")
        for path in paths:
            name = Path(path).name
            if self.fail_upload == name:
                raise wr.TransportError("gh release failed (1): error connecting to api.uploads.github.com")
            if self.drop_asset == name:
                continue
            if any(a["name"] == name for a in self.releases[rid]["assets"]):
                raise wr.TransportError(f"gh release failed (1): asset {name} already exists")
            data = Path(path).read_bytes()
            self.next += 1
            digest = "sha256:" + ("0" * 64 if self.corrupt_digest == name else wr.sha256_bytes(data))
            self.releases[rid]["assets"].append({"id": self.next, "name": name, "size": len(data),
                                                 "state": "uploaded", "digest": digest,
                                                 "updated_at": wr.iso(self.now), "_bytes": data})
        return b""

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["release", "upload"]:
            return self._upload(args)
        return self._api(args)

    def _api(self, args):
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
        if "/assets?name=" in path:
            # What the first publication attempt did. `gh api` cannot reach the upload host, so the real
            # CLI failed at connect time; here it is refused outright so no test can pass through it.
            raise AssertionError(f"assets must be uploaded with `gh release upload`, not `gh api`: {args}")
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
        return [c for c in self.calls if _method(c) != "GET"]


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
    assert [_method(c) for c in env["gh"].writes()] == ["POST", "upload", "upload", "PATCH"]   # draft, 2, publish
    rel = next(iter(env["gh"].releases.values()))
    assert rel["immutable"] is True and rel["draft"] is False
    # compatibility: the consumer's own transport and resolver pick it up for a later tip-off
    res = wr.Resolver(wr.GitHubTransport("o/r", env["gh"]), env["tmp"] / "consumer", clock=lambda: TIP - timedelta(minutes=90))
    got = res.resolve_prospective(TIP)
    assert got.tag == env["pkg"]["tag"] and wr.sha256_file(got.path) == wr.sha256_file(env["db"])
    assert set(got.publication["asset_ids"]) == {wr.DB_ASSET, wr.MANIFEST_ASSET}
    refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False), "tag_exists")


# --------------------------------------------------------------------------- `gh` CLI regressions
# Both of these reached a live GitHub and failed there. The fake cannot catch a wrong argument TYPE or a
# wrong HOST on its own, so the arguments themselves are asserted.


class TestGhArgumentRegressions:
    def _pairs(self, call):
        return [(call[i], call[i + 1]) for i, a in enumerate(call[:-1]) if a in ("-f", "-F", "-H")]

    def test_make_latest_is_sent_as_a_string_field(self, env):
        """REST `make_latest` is the string enum "true"/"false"/"legacy". `-F` sends a JSON boolean and
        GitHub rejects the request, which is how the first publication attempt failed."""
        env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False)
        draft = next(c for c in env["gh"].calls if c[:3] == ["api", "--method", "POST"])
        pairs = self._pairs(draft)
        assert ("-f", "make_latest=false") in pairs
        assert ("-F", "make_latest=false") not in pairs
        assert not any(f == "-F" and v.startswith("make_latest") for f, v in pairs)
        assert {("-F", "draft=true"), ("-F", "prerelease=false")} <= set(pairs)      # genuinely booleans

    def test_assets_are_uploaded_with_gh_release_upload(self, env):
        """`gh api --hostname uploads.github.com` is not a supported call -- the upload host is not an API
        host -- and the second attempt died there with `error connecting to api.uploads.github.com`."""
        env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False)
        uploads = [c for c in env["gh"].calls if c[:2] == ["release", "upload"]]
        tag = env["pkg"]["tag"]
        assert uploads == [["release", "upload", tag, str(env["pkg"]["gzip"]), "--repo", "o/r"],
                           ["release", "upload", tag, str(env["pkg"]["manifest"]), "--repo", "o/r"]]
        assert not any("--hostname" in c or "--input" in c for c in env["gh"].calls)
        assert not any("uploads.github.com" in a for c in env["gh"].calls for a in c)

    def test_no_call_ever_clobbers_or_edits_an_asset(self, env):
        """Standing rule: nothing overwrites a release asset. `--clobber` must not appear anywhere, and the
        only non-GET api calls are the draft, its publication and (on failure) its deletion."""
        env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False)
        assert not any("--clobber" in c for c in env["gh"].calls)
        assert [_method(c) for c in env["gh"].writes()] == ["POST", "upload", "upload", "PATCH"]

    def test_a_misnamed_package_file_is_refused_before_anything_is_created(self, env, tmp_path):
        """`gh release upload` names the asset from the basename, so the file on disk IS the asset name."""
        renamed = tmp_path / "warehouse.sqlite.gz.bak"
        renamed.write_bytes(env["pkg"]["gzip"].read_bytes())
        refused(lambda: env["p"].publish({**env["pkg"], "gzip": renamed}, target_commitish=SHA),
                "package_filename_mismatch")
        assert env["gh"].calls == []

    def test_an_upload_failure_on_the_upload_host_deletes_the_draft(self, env):
        env["gh"].fail_upload = wr.DB_ASSET
        e = refused(lambda: env["p"].publish(env["pkg"], target_commitish=SHA, dry_run=False), "upload_failed")
        assert "api.uploads.github.com" in e.detail and "deleted" in e.detail
        assert env["gh"].releases == {} and env["gh"].tags == set()
        assert [_method(c) for c in env["gh"].writes()] == ["POST", "upload", "DELETE"]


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
    assert not any(_method(c) == "PATCH" for c in env["gh"].calls)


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


def test_a_dataclass_finding_does_not_break_the_manifest(env, monkeypatch, capsys):
    """The real validator returns `TeamGameFinding` objects; the stubs above return plain dicts.

    A warehouse that passes validation while carrying any team-game finding could not be
    packaged at all: canonicalising the manifest raised TypeError from inside `build_manifest`,
    after validation had already passed. The findings must survive into the manifest as data.
    """
    from backend.scripts.validate_warehouse_integrity import TeamGameFinding

    finding = TeamGameFinding(game_id="401704652", team_espn_id="22",
                              classification="provider_inconsistency",
                              differences={"reb": {"players": 48.0, "team": 41.0}},
                              reason="espn_team_totals_inconsistent")
    monkeypatch.setattr(pub.wt, "validate",
                        lambda db, v: {"ok": True, "integrity_failures": [],
                                       "team_game_findings": [finding]})
    out = env["tmp"] / "cli-finding"
    code = pub.main(["--db", str(env["db"]), "--out", str(out), "--repo", "o/r", "--target-commitish", SHA,
                     "--generated-at", wr.iso(GEN)], runner=env["gh"], validator=StubValidator())
    r = json.loads(capsys.readouterr().out)
    assert code == 0 and r["status"] == "planned" and env["gh"].writes() == []
    m = json.loads((out / wr.MANIFEST_ASSET).read_text())
    kept = m["validation"]["checks"]["team_game_findings"]
    assert kept == [{"game_id": "401704652", "team_espn_id": "22",
                     "classification": "provider_inconsistency",
                     "differences": {"reb": {"players": 48.0, "team": 41.0}},
                     "reason": "espn_team_totals_inconsistent"}]
    assert wr.verify_manifest(m) == []
