"""The correction promotion procedure, against a local stand-in for the release.

Nothing here touches GitHub. Each test builds a tiny warehouse, a spec that
corrects one player line, and a `LocalRelease` directory holding the
"production" asset, then injects the failure under test.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from backend.scripts import promote_warehouse_correction as pw
from backend.scripts.promote_warehouse_correction import (
    PRODUCTION_ASSET, LocalRelease, LocalWorkflow, Promotion, PromotionError, RollbackFailed,
    Validation,
)
from backend.services.data.player_box import parse_box_score
from backend.services.data.player_ingest import ingest_box_score
from backend.services.data.warehouse import Warehouse

GAME, TEAM, OPP = "401000001", "7", "9"
FIXED = "2026-11-08T01:00:00+00:00"
REAL_SPEC = Path(__file__).resolve().parents[1] / "data/corrections/d2_20261106/spec.json"


def payload(reb_1001="5", reb_1002="3"):
    keys = ["minutes", "points", "rebounds", "assists"]
    athletes = [
        {"athlete": {"id": aid, "guid": f"g-{aid}", "displayName": f"Player {aid}", "shortName": aid},
         "starter": True, "didNotPlay": False, "ejected": False, "stats": ["30", "10", reb, "2"]}
        for aid, reb in (("1001", reb_1001), ("1002", reb_1002))
    ]
    return {
        "header": {"id": GAME, "season": {"year": 2027, "type": 2}, "competitions": [{
            "date": "2026-10-27T02:00Z", "status": {"type": {"state": "post", "completed": True}},
            "competitors": [{"team": {"id": TEAM}}, {"team": {"id": OPP}}]}]},
        "boxscore": {"players": [{"team": {"id": TEAM}, "statistics": [{
            "keys": keys, "names": ["MIN", "PTS", "REB", "AST"], "athletes": athletes}]}]},
    }


def hashes(doc):
    return {l.athlete_id: l.source_hash for l in parse_box_score(doc).lines}


def gz(path: Path, dest: Path) -> Path:
    pw.gzip_deterministic(path, dest)
    return dest


class Clock:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f"2026-11-08T01:{self.n // 60:02d}:{self.n % 60:02d}+00:00"


class FakeValidator:
    """A faithful miniature of the reconciliation lifecycle for the one fixture game."""

    def __init__(self):
        self.calls = []
        self.fail_on_call = None

    def __call__(self, path, manifest):
        self.calls.append(path)
        if self.fail_on_call == len(self.calls):
            return Validation(23, 24, {}, ["forced failure"], "1 of 1 unchanged")
        import sqlite3
        conn = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        reb = conn.execute("SELECT reb FROM courtgeek_player_games WHERE athlete_id = '1001'").fetchone()[0]
        conn.close()
        entry = manifest["reconciliation_exceptions"][0]
        corrected = reb == 6
        if entry["status"] == "resolved":
            ok = pw.dt.datetime.fromisoformat(entry["resolution"]["resolved_at"]) is not None
            state = "resolved" if corrected and ok else "regressed"
        else:
            state = "stale" if corrected else "known_unresolved"
        passed = 24 if state in ("resolved", "known_unresolved") else 23
        return Validation(passed, 24, {state: 1}, [] if passed == 24 else [state], "1 of 1 unchanged")


@pytest.fixture()
def env(tmp_path):
    wh = Warehouse(tmp_path / "prod.sqlite")
    wh.migrate()
    for espn in (TEAM, OPP):
        wh.upsert_team(espn_id=espn, display_name=f"Team {espn}")
    ingest_box_score(wh, parse_box_score(payload()), fetched_at="2026-10-27T05:00:00+00:00",
                     observed_at="2026-10-27T05:00:01+00:00")
    wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before = {r["athlete_id"]: r["source_hash"] for r in
              wh.conn.execute("SELECT athlete_id, source_hash FROM courtgeek_player_games")}
    wh.close()

    corrected = payload(reb_1001="6")
    raw = json.dumps(corrected).encode()
    spec_dir = tmp_path / "spec"
    (spec_dir / "payloads").mkdir(parents=True)
    (spec_dir / "payloads" / f"{GAME}.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    after = hashes(corrected)
    spec = {
        "id": "test_fix", "games": [{
            "game_id": GAME, "team_espn_id": TEAM, "opponent_espn_id": OPP,
            "payload": f"payloads/{GAME}.json.gz", "payload_sha256": hashlib.sha256(raw).hexdigest(),
            "retrieved_at": "2026-10-28T00:00:00+00:00", "line_hashes": after}],
        "excluded_games": [{"game_id": "401000009", "reason": "not this correction"}],
        "allowlist": [{"game_id": GAME, "athlete_id": "1001", "field": "reb", "before": 5.0, "after": 6.0,
                       "before_hash": before["1001"], "after_hash": after["1001"]}],
        "resolves": [{"game_id": GAME, "team_espn_id": TEAM, "reason": "d2_pending_correction"}],
        "expected_classification": {"before": {"known_unresolved": 1}, "after": {"resolved": 1}},
        "zero_minute_baseline_count": 1,
    }
    (spec_dir / "spec.json").write_text(json.dumps(spec))

    manifest = tmp_path / "manifest.json"
    other = {"game_id": "401000002", "team_espn_id": "4", "status": "known_unresolved",
             "reason": "olbrich_unattributed_line"}
    manifest.write_text(json.dumps({
        "unavailable_games": [], "identity_omissions": [], "verified_zero_minute_appearances": ["x"],
        "reconciliation_exceptions": [
            {"game_id": GAME, "team_espn_id": TEAM, "status": "known_unresolved",
             "reason": "d2_pending_correction", "evidence": []}, other]}, indent=2))

    release = LocalRelease(tmp_path / "release")
    prod_gz = gz(tmp_path / "prod.sqlite", tmp_path / "prod.sqlite.gz")
    release.seed(prod_gz, PRODUCTION_ASSET)
    return {"tmp": tmp_path, "spec": pw.load_spec(spec_dir / "spec.json"), "spec_dir": spec_dir,
            "manifest": manifest, "release": release, "prod_sha": pw.sha256(prod_gz),
            "workflow": LocalWorkflow(), "validator": FakeValidator()}


def promotion(env, **over):
    kw = dict(workdir=env["tmp"] / "work", manifest_path=env["manifest"],
              expect_production_sha256=env["prod_sha"], validator=env["validator"],
              clock=Clock(), log=lambda _: None)
    kw.update(over)
    return Promotion(env["spec"], env["release"], env["workflow"], **kw)


def snapshot(env):
    return ({a.name: a.digest for a in env["release"].assets()}, env["manifest"].read_bytes())


def production_digest(env):
    return pw._find(env["release"], PRODUCTION_ASSET).digest


def assert_untouched(env, before):
    assert snapshot(env) == before
    assert env["workflow"].enabled


class TestSuccessfulPromotion:
    def test_publishes_the_candidate_keeps_the_backup_and_resolves_the_manifest(self, env):
        record = promotion(env).run()
        assets = {a.name: a.digest for a in env["release"].assets()}
        assert assets[PRODUCTION_ASSET] == f"sha256:{record['candidate_sha256']}"
        assert assets[record["backup_asset"]] == f"sha256:{env['prod_sha']}"
        assert not any("staged" in name for name in assets)
        manifest = json.loads(env["manifest"].read_text())
        entry, other = manifest["reconciliation_exceptions"]
        assert entry["status"] == "resolved"
        assert entry["resolution"]["resolved_at"] == record["published_at"]
        assert entry["resolution"]["candidate_sha256"] == record["candidate_sha256"]
        assert other["status"] == "known_unresolved" and "resolution" not in other
        assert record["manifest_sha256"] == hashlib.sha256(env["manifest"].read_bytes()).hexdigest()
        assert env["workflow"].log == ["disable", "enable"]

    def test_the_manifest_written_is_the_one_validated(self, env):
        promotion(env).run()
        on_disk = json.loads(env["manifest"].read_text())
        # The last validation saw the manifest re-read from disk.
        assert env["validator"](env["tmp"] / "work/published.sqlite", on_disk).tally == {"resolved": 1}

    def test_verify_confirms_the_corrections_are_published(self, env):
        promotion(env).run()
        assert pw.verify_production(env["release"], env["spec"], env["tmp"])["corrections_present"] == 1

    def test_the_build_is_deterministic(self, env, tmp_path):
        payloads = pw.load_payloads(env["spec"])
        shas = []
        for n in (1, 2):
            out = tmp_path / f"c{n}.sqlite"
            pw.build_candidate(tmp_path / "prod.sqlite", out, env["spec"], payloads, observed_at=FIXED)
            shas.append((pw.sha256(out), pw.sha256(gz(out, tmp_path / f"c{n}.gz"))))
        assert shas[0] == shas[1]


class TestAbortsBeforePublishing:
    def test_a_changed_production_sha(self, env):
        before = snapshot(env)
        with pytest.raises(PromotionError, match="not the reviewed"):
            promotion(env, expect_production_sha256="0" * 64).run()
        assert_untouched(env, before)

    def test_production_replaced_by_a_daily_run_after_the_build(self, env, tmp_path):
        upload = env["release"].upload
        daily = gz(tmp_path / "prod.sqlite", tmp_path / "daily.gz")

        def racing_upload(path, name):
            if name == PRODUCTION_ASSET:                 # the daily run's own republish
                return upload(path, name)
            asset = upload(path, name)
            env["release"].replace_production(daily)   # same bytes, new asset: still a different upload
            return asset

        env["release"].upload = racing_upload
        with pytest.raises(PromotionError, match="production changed"):
            promotion(env).run()
        names = {a.name for a in env["release"].assets()}
        assert names == {PRODUCTION_ASSET}
        assert json.loads(env["manifest"].read_text())["reconciliation_exceptions"][0]["status"] == "known_unresolved"

    def test_a_daily_run_already_in_progress(self, env):
        before = snapshot(env)
        env["workflow"].active_runs = 1
        with pytest.raises(PromotionError, match="queued or running"):
            promotion(env).run()
        assert_untouched(env, before)
        assert env["workflow"].log == ["disable", "enable"]

    def test_a_daily_run_starting_mid_promotion(self, env):
        before = snapshot(env)
        upload = env["release"].upload

        def upload_then_run_starts(path, name):
            asset = upload(path, name)
            env["workflow"].active_runs = 1
            return asset

        env["release"].upload = upload_then_run_starts
        with pytest.raises(PromotionError, match="started during promotion"):
            promotion(env).run()
        assert_untouched(env, before)

    def test_an_interrupted_upload(self, env):
        before = snapshot(env)
        env["release"].faults["upload_interrupted"] = ConnectionError("upload interrupted")
        with pytest.raises(ConnectionError):
            promotion(env).run()
        assert_untouched(env, before)   # the partial staged asset was removed

    def test_a_corrupted_upload(self, env):
        before = snapshot(env)
        env["release"].faults["upload_corrupted"] = True
        with pytest.raises(PromotionError, match="staged upload"):
            promotion(env).run()
        assert_untouched(env, before)

    def test_production_failing_validation(self, env):
        before = snapshot(env)
        env["validator"].fail_on_call = 1
        with pytest.raises(PromotionError, match="production with the current manifest"):
            promotion(env).run()
        assert_untouched(env, before)

    def test_a_candidate_failing_validation_is_never_uploaded(self, env):
        before = snapshot(env)
        env["validator"].fail_on_call = 2
        with pytest.raises(PromotionError, match="candidate with the resolved manifest"):
            promotion(env).run()
        assert_untouched(env, before)

    def test_a_change_outside_the_allowlist(self, env):
        spec = env["spec"]
        spec.doc["allowlist"] = []                       # the payload still changes 1001
        with pytest.raises(PromotionError):
            promotion(env).run()

    def test_a_tampered_payload(self, env):
        path = env["spec_dir"] / f"payloads/{GAME}.json.gz"
        path.write_bytes(gzip.compress(json.dumps(payload(reb_1001="7")).encode(), mtime=0))
        with pytest.raises(PromotionError, match="SHA-256"):
            pw.load_payloads(env["spec"])

    def test_an_already_resolved_entry_is_refused(self, env):
        doc = json.loads(env["manifest"].read_text())
        doc["reconciliation_exceptions"][0]["status"] = "provider_inconsistency"
        with pytest.raises(PromotionError, match="not open"):
            pw.resolve_manifest(doc, env["spec"], resolved_at=FIXED, base_sha256="a", candidate_sha256="b")


class TestRollback:
    def test_a_failed_swap_restores_production(self, env):
        env["release"].faults[f"rename:{promotion(env).staged_name}"] = ConnectionError("network")
        before_manifest = env["manifest"].read_bytes()
        with pytest.raises(ConnectionError):
            promotion(env).run()
        assert production_digest(env) == f"sha256:{env['prod_sha']}"
        assert env["manifest"].read_bytes() == before_manifest
        assert not any("staged" in a.name for a in env["release"].assets())
        assert env["workflow"].enabled

    def test_a_failed_first_rename_leaves_production_in_place(self, env):
        env["release"].faults[f"rename:{PRODUCTION_ASSET}"] = ConnectionError("network")
        with pytest.raises(ConnectionError):
            promotion(env).run()
        assert production_digest(env) == f"sha256:{env['prod_sha']}"

    def test_a_failed_manifest_write_rolls_the_warehouse_back(self, env, monkeypatch):
        before_manifest = env["manifest"].read_bytes()
        real = pw.write_atomically
        calls = []

        def failing(path, data):
            calls.append(path)
            if len(calls) == 1:
                raise OSError("disk full")
            real(path, data)

        monkeypatch.setattr(pw, "write_atomically", failing)
        with pytest.raises(OSError):
            promotion(env).run()
        assert production_digest(env) == f"sha256:{env['prod_sha']}"
        assert env["manifest"].read_bytes() == before_manifest

    def test_a_published_warehouse_failing_validation_rolls_back(self, env):
        env["validator"].fail_on_call = 3
        with pytest.raises(PromotionError, match="published warehouse"):
            promotion(env).run()
        assert production_digest(env) == f"sha256:{env['prod_sha']}"

    def test_a_process_that_died_mid_swap_is_recovered_from_its_journal(self, env):
        p = promotion(env)
        env["release"].faults[f"rename:{p.staged_name}"] = KeyboardInterrupt()
        p.rollback = lambda: None                        # the process died before handling it
        with pytest.raises(KeyboardInterrupt):
            p.run()
        # The gap: no production asset, so the daily restore fails closed.
        assert pw._find(env["release"], PRODUCTION_ASSET) is None
        journal = json.loads(p.journal_path.read_text())
        pw.rollback(env["release"], journal, log=lambda _: None)
        assert production_digest(env) == f"sha256:{env['prod_sha']}"

    def test_rollback_after_a_promotion_restores_the_original(self, env):
        p = promotion(env)
        p.run()
        pw.rollback(env["release"], json.loads(p.journal_path.read_text()), log=lambda _: None)
        assert production_digest(env) == f"sha256:{env['prod_sha']}"
        assert json.loads(env["manifest"].read_text())["reconciliation_exceptions"][0]["status"] == "known_unresolved"

    def test_rollback_refuses_once_a_daily_run_has_published_over_the_promotion(self, env, tmp_path):
        p = promotion(env)
        p.run()
        newer = tmp_path / "newer.sqlite.gz"
        newer.write_bytes(b"a later daily run")
        env["release"].replace_production(newer)
        with pytest.raises(RollbackFailed, match="later run"):
            pw.rollback(env["release"], json.loads(p.journal_path.read_text()), log=lambda _: None)
        assert production_digest(env) == f"sha256:{pw.sha256(newer)}"

    def test_rollback_without_a_backup_fails_and_keeps_the_workflow_disabled(self, env):
        p = promotion(env)
        env["release"].faults[f"rename:{p.staged_name}"] = ConnectionError("network")
        delete_backup = pw.rollback

        def lose_backup(release, journal, **kw):
            backup = pw._find(release, journal["backup_name"])
            release.delete(backup)
            Path(journal["backup_path"]).unlink()
            return delete_backup(release, journal, **kw)

        pw_rollback, pw.rollback = pw.rollback, lose_backup
        try:
            with pytest.raises(RollbackFailed):
                p.run()
        finally:
            pw.rollback = pw_rollback
        assert env["workflow"].enabled is False
        assert env["workflow"].log == ["disable"]


class TestSafetyRails:
    def test_the_cli_refuses_github_without_execute(self):
        with pytest.raises(SystemExit, match="--execute"):
            pw.main(["rollback", "--journal", "x.json"])

    def test_a_spec_cannot_apply_an_excluded_game(self, env):
        doc = env["spec"].doc
        doc["excluded_games"].append({"game_id": GAME, "reason": "x"})
        env["spec"].path.write_text(json.dumps(doc))
        with pytest.raises(PromotionError, match="excluded"):
            pw.load_spec(env["spec"].path)

    def test_github_upload_never_clobbers_and_swaps_by_rename(self, tmp_path):
        calls = []

        class Proc:
            stdout = json.dumps({"assets": [{"id": 5, "name": "a.gz", "digest": "sha256:1"}]})

        def runner(cmd, **kw):
            calls.append(cmd)
            return Proc()

        release = pw.GitHubRelease("o/r", runner=runner)
        f = tmp_path / "a.gz"
        f.write_bytes(b"x")
        release.upload(f, "a.gz")
        release.rename(pw.Asset("5", "a.gz", None), "b.gz")
        assert "--clobber" not in calls[0]
        assert calls[-1][:4] == ["gh", "api", "-X", "PATCH"] and "name=b.gz" in calls[-1]


#: The audited D2 allowlist: (game, athlete, team, field, before, after).
D2_ALLOWLIST = [
    ("401909922", "4066372", "8", "reb", 1.0, 0.0),
    ("401909927", "3149673", "11", "reb", 4.0, 5.0),
    ("401909927", "4395712", "11", "ast", 5.0, 4.0),
    ("401909927", "4396909", "11", "reb", 2.0, 1.0),
    ("401909927", "4595400", "29", "reb", 3.0, 2.0),
    ("401909927", "5112087", "29", "reb", 1.0, 2.0),
    ("401909932", "4592714", "21", "ast", 2.0, 1.0),
]
EVIDENCE_ENV = "COURTGEEK_D2_EVIDENCE_DIR"       # where externally retained payloads were restored
REQUIRE_EVIDENCE_ENV = "COURTGEEK_REQUIRE_D2_EVIDENCE"
SHA256 = __import__("re").compile(r"^[0-9a-f]{64}$")


def spec_without_payloads(tmp_path) -> pw.Spec:
    """The committed D2 spec, copied where no payload exists."""
    (tmp_path / "d2").mkdir()
    (tmp_path / "d2" / "spec.json").write_bytes(REAL_SPEC.read_bytes())
    return pw.load_spec(tmp_path / "d2" / "spec.json")


class TestTheD2Spec:
    """The committed spec itself. These checks need no ESPN payload and prove
    only that the spec is complete and self-consistent, not that ESPN's
    corrections were verified: that is TestTheD2RealEvidence."""

    def test_the_spec_is_internally_consistent(self):
        spec = pw.load_spec(REAL_SPEC)                    # load_spec enforces its own consistency rules
        assert spec.id == "d2_20261106"
        assert [g["game_id"] for g in spec.games] == ["401909922", "401909927", "401909932"]
        assert sorted(spec.resolves) == [("401909922", "8"), ("401909927", "11"), ("401909932", "21")]
        assert [g["game_id"] for g in spec.doc["excluded_games"]] == ["401909909"]
        assert spec.doc["expected_classification"] == {
            "before": {"known_unresolved": 20, "provider_inconsistency": 2},
            "after": {"known_unresolved": 17, "provider_inconsistency": 2, "resolved": 3}}
        assert spec.doc["zero_minute_baseline_count"] == 227
        assert spec.doc["preserved_corrections"] == [
            {"game_id": "401909095", "athlete_id": "5211983", "kind": "retraction"}]

    def test_the_allowlist_is_exactly_the_seven_audited_rows(self):
        spec = pw.load_spec(REAL_SPEC)
        got = [(a["game_id"], a["athlete_id"], a["team_espn_id"], a["field"], a["before"], a["after"])
               for a in spec.doc["allowlist"]]
        assert got == D2_ALLOWLIST

    def test_every_evidence_hash_is_pinned(self):
        spec = pw.load_spec(REAL_SPEC)
        for game in spec.games:
            assert SHA256.match(game["payload_sha256"])
            assert game["payload"] == f"payloads/{game['game_id']}.json.gz"
            assert game["line_hashes"] and all(SHA256.match(h) for h in game["line_hashes"].values())
        for a in spec.doc["allowlist"]:
            game = next(g for g in spec.games if g["game_id"] == a["game_id"])
            assert SHA256.match(a["before_hash"]) and a["before_hash"] != a["after_hash"]
            assert game["line_hashes"][a["athlete_id"]] == a["after_hash"]

    def test_the_committed_manifest_is_not_resolved(self):
        manifest = json.loads(pw.MANIFEST.read_text())
        statuses = {(e["game_id"], e["team_espn_id"]): e["status"] for e in manifest["reconciliation_exceptions"]}
        assert all(statuses[k] == "known_unresolved" for k in pw.load_spec(REAL_SPEC).resolves)


class TestPromotionFailsClosedWithoutEvidence:
    def test_missing_evidence_is_refused(self, tmp_path):
        with pytest.raises(PromotionError, match="evidence is unavailable"):
            pw.load_payloads(spec_without_payloads(tmp_path))

    def test_evidence_with_the_wrong_bytes_is_refused(self, tmp_path):
        spec = spec_without_payloads(tmp_path)
        for game in spec.games:                            # well-formed gzip, not the audited bytes
            path = tmp_path / "d2" / game["payload"]
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(gzip.compress(json.dumps(payload()).encode(), mtime=0))
        with pytest.raises(PromotionError, match="SHA-256"):
            pw.load_payloads(spec)

    def test_unreadable_evidence_is_refused(self, tmp_path):
        spec = spec_without_payloads(tmp_path)
        for game in spec.games:
            path = tmp_path / "d2" / game["payload"]
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"not gzip")
        with pytest.raises(PromotionError, match="unreadable"):
            pw.load_payloads(spec)

    def test_promotion_stops_before_touching_the_workflow_or_release(self, env, tmp_path):
        (env["spec_dir"] / f"payloads/{GAME}.json.gz").unlink()
        before = snapshot(env)
        with pytest.raises(PromotionError, match="evidence is unavailable"):
            promotion(env).run()
        assert env["workflow"].log == [] and env["workflow"].enabled
        assert snapshot(env) == before
        assert not (env["tmp"] / "work" / "journal.json").exists()

    def test_an_evidence_directory_elsewhere_is_used_and_verified(self, env, tmp_path):
        elsewhere = tmp_path / "retained"
        (elsewhere / "payloads").mkdir(parents=True)
        src = env["spec_dir"] / f"payloads/{GAME}.json.gz"
        (elsewhere / "payloads" / src.name).write_bytes(src.read_bytes())
        src.unlink()
        assert sorted(pw.load_payloads(env["spec"], elsewhere)) == [GAME]
        with pytest.raises(PromotionError, match="evidence is unavailable"):
            pw.load_payloads(env["spec"])

    def test_the_cli_reports_missing_evidence_as_a_failure(self, env, capsys):
        (env["spec_dir"] / f"payloads/{GAME}.json.gz").unlink()
        code = pw.main(["promote", "--local-release", str(env["tmp"] / "release"),
                        "--spec", str(env["spec_dir"] / "spec.json"), "--workdir", str(env["tmp"] / "work"),
                        "--manifest", str(env["manifest"]), "--expect-production-sha256", env["prod_sha"]])
        assert code == 1 and "evidence is unavailable" in capsys.readouterr().err


def real_evidence_dir() -> Path:
    import os
    return Path(os.environ.get(EVIDENCE_ENV) or REAL_SPEC.parent)


class TestTheD2RealEvidence:
    """Verifies the authentic archived ESPN payloads when they are provided.

    The payloads are retained outside git. Without them these tests skip, and
    nothing else in this file is evidence that the D2 corrections are real.
    Set COURTGEEK_REQUIRE_D2_EVIDENCE=1 to make a missing payload fail instead
    (for example on the machine that will run the promotion).
    """

    @pytest.fixture()
    def evidence(self):
        import os
        spec = pw.load_spec(REAL_SPEC)
        root = real_evidence_dir()
        if not all((root / g["payload"]).is_file() for g in spec.games):
            if os.environ.get(REQUIRE_EVIDENCE_ENV) == "1":
                pytest.fail(f"authentic D2 evidence required but not found under {root}")
            pytest.skip(f"authentic D2 ESPN evidence not provided under {root}: real corrections NOT verified")
        return spec, pw.load_payloads(spec, root)

    def test_the_archived_payloads_match_the_spec(self, evidence):
        spec, payloads = evidence
        assert sorted(payloads) == ["401909922", "401909927", "401909932"]

    def test_each_allowlisted_value_is_what_espn_published(self, evidence):
        spec, payloads = evidence
        for game_id, athlete, team, field, before, after in D2_ALLOWLIST:
            line = next(l for l in payloads[game_id].lines if l.athlete_id == athlete)
            assert line.espn_team_id == team and getattr(line, field) == after != before
            assert line.source_hash == spec.allowlist[(game_id, athlete)]["after_hash"]
