"""Training eligibility and leakage safeguards for player models.

Every test builds a small `tmp_path` warehouse. Team-game reconciliation is
the integrity validator's own, so an exception here behaves exactly as it
does in production.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from backend.scripts import report_training_eligibility as report
from backend.services.data import player_eligibility as pe
from backend.services.data import player_features as pf
from backend.services.data.warehouse import Warehouse

UTC = dt.timezone.utc
RECORDED = "2026-11-07T00:00:00+00:00"


@pytest.fixture()
def wh(tmp_path):
    w = Warehouse(tmp_path / "w.sqlite")
    w.migrate()
    with w.transaction() as c:
        c.execute("INSERT INTO competitions (competition_id, name) VALUES ('nba', 'NBA')")
    return w


def team(wh, espn, conference="East"):
    tid = wh.upsert_team(espn_id=espn, display_name=f"Team {espn}")
    with wh.transaction() as c:
        c.execute("UPDATE teams SET conference = ? WHERE team_id = ?", (conference, tid))
    return tid


def game(wh, gid, day, home, away, scores=(10, 10), season=2026, season_type=2, hour=0):
    with wh.transaction() as c:
        c.execute("INSERT INTO games (game_id, source, competition_id, season, season_type, date_utc, "
                  "home_team_id, away_team_id, home_score, away_score, fetched_at) "
                  "VALUES (?, 'espn', 'nba', ?, ?, ?, ?, ?, ?, ?, ?)",
                  (gid, season, season_type, f"{day}T{hour:02d}:00:00+00:00", home, away, *scores, RECORDED))


def row(wh, gid, athlete, team_id, opp, *, dnp=0, minutes=240.0, pts=10.0, reb=5.0, ast=2.0,
        source_hash=None, season=2026, season_type=2):
    day = wh.conn.execute("SELECT date_utc FROM games WHERE game_id = ?", (gid,)).fetchone()[0]
    with wh.transaction() as c:
        c.execute("INSERT OR IGNORE INTO courtgeek_athletes (provider, athlete_id, display_name, first_seen_utc, "
                  "last_seen_utc) VALUES ('espn', ?, 'Same Name', ?, ?)", (athlete, day, day))
        c.execute("INSERT INTO courtgeek_player_games (game_id, provider, athlete_id, team_id, opponent_team_id, "
                  "date_utc, season, season_type, did_not_play, dnp_reason, minutes, pts, reb, ast, source, "
                  "source_hash, observed_at, fetched_at, source_line_count) VALUES "
                  "(?, 'espn', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'espn:summary', ?, ?, ?, 1)",
                  (gid, athlete, team_id, opp, day, season, season_type, dnp, "COACH'S DECISION" if dnp else None,
                   None if dnp else minutes, None if dnp else pts, None if dnp else reb, None if dnp else ast,
                   source_hash or f"h-{gid}-{athlete}", RECORDED, RECORDED))


def manifest(*exceptions, zero=(), unavailable=(), omissions=()):
    return {"reconciliation_exceptions": list(exceptions), "verified_zero_minute_appearances": list(zero),
            "unavailable_games": list(unavailable), "identity_omissions": list(omissions)}


def exception(gid, team_espn, opp_espn, day, differences, status="known_unresolved", reason="test"):
    entry = {"game_id": gid, "team_espn_id": team_espn, "opponent_espn_id": opp_espn, "date": day,
             "status": status, "reason": reason, "recorded_at": RECORDED, "differences": differences,
             "evidence": [{"source": "espn_summary", "retrieved_at": RECORDED, "detail": "test"}]}
    if status == "resolved":
        entry["resolution"] = {"resolved_at": RECORDED,
                               "evidence": [{"source": "espn_summary", "retrieved_at": RECORDED, "detail": "t"}]}
    return entry


def evaluate(wh, doc=None, specs=(), reconcile=None):
    conn = wh.conn
    obs = pe.load_observations(conn)
    ctx = pe.build_context(conn, doc or manifest(), list(specs), reconcile=reconcile)
    verdicts = pe.evaluate_rows(obs, ctx)
    return {(v.observation.game_id, v.observation.athlete_id): v for v in verdicts}, obs, ctx


def all_reconcile(conn, doc):
    """Feature tests isolate windows from team totals: every team-game reconciles."""
    return []


def features(wh, doc=None, specs=(), cutoffs=None):
    verdicts, obs, ctx = evaluate(wh, doc, specs, reconcile=all_reconcile)
    home = {r[0]: r[1] for r in wh.conn.execute("SELECT game_id, home_team_id FROM games")}
    samples = pf.build_features(list(verdicts.values()), home, pe.unknown_appearances(obs, ctx), cutoffs=cutoffs)
    return {(s.game_id, s.athlete_id): s for s in samples}


@pytest.fixture()
def pair(wh):
    return team(wh, "1"), team(wh, "2")


def balanced_game(wh, gid, day, a, b, *, hour=0, **away_row):
    """A reconciling game: one 240-minute player a side scoring the team's points."""
    game(wh, gid, day, a, b, hour=hour)
    row(wh, gid, f"x{gid}", b, a, **away_row)


class TestParticipation:
    def test_dnp_is_a_participation_label_never_a_zero(self, wh, pair):
        a, b = pair
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "p", a, b)
        row(wh, "g1", "d", a, b, dnp=1)
        v, _, _ = evaluate(wh)
        assert v[("g1", "d")].eligible("participation")
        assert all(v[("g1", "d")].reasons[t] == [pe.DID_NOT_PLAY] for t in pe.VALUE_TARGETS)
        assert all(v[("g1", "p")].eligible(t) for t in pe.TARGETS)

    def test_missing_statistic_loses_only_that_target_and_zero_is_kept(self, wh, pair):
        a, b = pair
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "m", a, b, minutes=200.0, reb=None)
        row(wh, "g1", "z", a, b, minutes=40.0, pts=0.0, reb=0.0, ast=0.0)
        v, _, _ = evaluate(wh)
        assert v[("g1", "m")].reasons == {"reb": [pe.MISSING_STATISTIC]}
        assert all(v[("g1", "z")].eligible(t) for t in pe.TARGETS)

    def test_a_verified_zero_minute_appearance_is_eligible(self, wh, pair):
        a, b = pair
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "p", a, b)
        row(wh, "g1", "z", a, b, minutes=0.0, pts=0.0, reb=0.0, ast=0.0, source_hash="hz")
        v, _, _ = evaluate(wh, manifest(zero=["g1:z:hz"]))
        assert all(v[("g1", "z")].eligible(t) for t in pe.TARGETS)

    @pytest.mark.parametrize("baseline", [[], ["g1:z:other-hash"]])
    def test_an_unverified_zero_minute_row_is_excluded(self, wh, pair, baseline):
        a, b = pair
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "p", a, b)
        row(wh, "g1", "z", a, b, minutes=0.0, pts=0.0, reb=0.0, ast=0.0, source_hash="hz")
        v, _, _ = evaluate(wh, manifest(zero=baseline))
        assert v[("g1", "z")].reasons["pts"] == [pe.ZERO_MINUTE_UNVERIFIED]
        assert v[("g1", "z")].eligible("participation") and not v[("g1", "z")].usable_history

    def test_a_non_franchise_game_is_excluded_entirely(self, wh):
        east, west = team(wh, "31", None), team(wh, "32", None)
        game(wh, "as", "2026-02-15", east, west)
        row(wh, "as", "p", east, west)
        v, _, _ = evaluate(wh)
        assert all(v[("as", "p")].reasons[t] == [pe.NON_FRANCHISE_GAME] for t in pe.TARGETS)


class TestReconciliationExceptions:
    def _short_game(self, wh, a, b):
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "p", a, b, pts=8.0)        # 2 points short of the team's 10

    def test_an_open_exception_excludes_value_targets_on_that_side_only(self, wh, pair):
        a, b = pair
        self._short_game(wh, a, b)
        doc = manifest(exception("g1", "1", "2", "2026-01-01", {"pts": {"players": 8, "team": 10}}))
        v, _, _ = evaluate(wh, doc)
        assert v[("g1", "p")].reasons["pts"] == [pe.TEAM_GAME_EXCEPTION_OPEN]
        assert v[("g1", "p")].eligible("participation") and v[("g1", "p")].usable_history
        assert all(v[("g1", "xg1")].eligible(t) for t in pe.TARGETS)   # the opponent reconciles

    def test_an_unexplained_discrepancy_is_unusable_even_as_history(self, wh, pair):
        a, b = pair
        self._short_game(wh, a, b)
        v, _, _ = evaluate(wh)
        assert v[("g1", "p")].reasons["pts"] == [pe.TEAM_GAME_UNRECONCILED]
        assert not v[("g1", "p")].usable_history

    def test_a_mismatched_exception_is_unreconciled(self, wh, pair):
        a, b = pair
        self._short_game(wh, a, b)
        doc = manifest(exception("g1", "1", "2", "2026-01-01", {"pts": {"players": 7, "team": 10}}))
        v, _, _ = evaluate(wh, doc)
        assert v[("g1", "p")].reasons["pts"] == [pe.TEAM_GAME_UNRECONCILED]

    @pytest.mark.parametrize("status", ["known_unresolved", "resolved"])
    def test_once_the_discrepancy_is_gone_the_rows_are_eligible(self, wh, pair, status):
        a, b = pair
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "p", a, b)                 # corrected: reconciles now (stale or resolved)
        doc = manifest(exception("g1", "1", "2", "2026-01-01", {"pts": {"players": 8, "team": 10}}, status))
        v, _, _ = evaluate(wh, doc)
        assert all(v[("g1", "p")].eligible(t) for t in pe.TARGETS)

    def test_a_pending_correction_row_is_excluded_until_production_changes(self, wh, pair):
        a, b = pair
        balanced_game(wh, "g1", "2026-01-01", a, b)
        row(wh, "g1", "p", a, b, source_hash="before")
        spec = {"allowlist": [{"game_id": "g1", "athlete_id": "p", "before_hash": "before"}]}
        v, _, _ = evaluate(wh, specs=[spec])
        assert v[("g1", "p")].reasons["reb"] == [pe.PENDING_CORRECTION]
        assert v[("g1", "p")].eligible("participation") and not v[("g1", "p")].usable_history
        spec["allowlist"][0]["before_hash"] = "an-older-hash"   # production now holds the corrected row
        v, _, _ = evaluate(wh, specs=[spec])
        assert all(v[("g1", "p")].eligible(t) for t in pe.TARGETS)


def series(wh, a, b, athlete, n, *, start=1, team_id=None, opp=None, **kw):
    for i in range(start, start + n):
        gid = f"s{i:02d}"
        if wh.conn.execute("SELECT 1 FROM games WHERE game_id = ?", (gid,)).fetchone() is None:
            balanced_game(wh, gid, f"2026-01-{i:02d}", a, b)
        kw.setdefault("minutes", 200.0)
        row(wh, gid, athlete, team_id or a, opp or b, pts=float(i), **kw)


class TestFeatures:
    def test_rolling_windows_use_only_earlier_games(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 12)
        s = features(wh)
        assert s[("s11", "p")].features["pts_l3_mean"] == (8 + 9 + 10) / 3
        assert s[("s11", "p")].features["pts_l10_mean"] == sum(range(1, 11)) / 10
        assert s[("s11", "p")].window_ok(10)

    def test_changing_the_target_and_future_games_changes_no_feature(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 12)
        before = features(wh)[("s08", "p")].features
        with wh.transaction() as c:
            c.execute("UPDATE courtgeek_player_games SET pts = 99, reb = 99, ast = 99, minutes = 1, starter = 1 "
                      "WHERE athlete_id = 'p' AND game_id >= 's08'")
            c.execute("UPDATE games SET home_score = 150, away_score = 3 WHERE game_id >= 's08'")
        assert features(wh)[("s08", "p")].features == before

    def test_a_game_still_in_progress_at_the_cutoff_is_not_read(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 3)
        balanced_game(wh, "late", "2026-01-03", a, b, hour=22)   # starts 22h after s03
        row(wh, "late", "p", a, b, pts=50.0)
        cutoff = dt.datetime(2026, 1, 4, 1, tzinfo=UTC)          # 3h after "late" tipped off
        s = features(wh, cutoffs={("late", "p"): dt.datetime(2026, 1, 3, 22, tzinfo=UTC)})
        assert s[("late", "p")].features["pts_l3_mean"] == 2.0     # s01..s03, not itself
        balanced_game(wh, "next", "2026-01-04", a, b, hour=2)
        row(wh, "next", "p", a, b)
        s = features(wh, cutoffs={("next", "p"): cutoff})
        assert s[("next", "p")].features["pts_l3_mean"] == 2.0     # "late" not finished by the cutoff

    def test_a_cutoff_after_tip_off_is_refused(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 2)
        with pytest.raises(pf.LeakageError, match="after tip-off"):
            features(wh, cutoffs={("s02", "p"): dt.datetime(2026, 1, 2, 1, tzinfo=UTC)})

    def test_insufficient_history_is_flagged_per_window(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 5)
        s = features(wh)[("s05", "p")]
        assert s.window_ok(3) and s.window_reasons[5] == [pe.INSUFFICIENT_HISTORY]

    def test_dnp_rows_are_not_appearances(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 3)
        balanced_game(wh, "s04", "2026-01-04", a, b)
        row(wh, "s04", "p", a, b, dnp=1)
        balanced_game(wh, "s05", "2026-01-05", a, b)
        row(wh, "s05", "p", a, b)
        s = features(wh)[("s05", "p")]
        assert s.features["pts_l3_mean"] == 2.0 and s.features["dnp_last_10_team_games"] == 1.0

    def test_an_unusable_row_flags_later_windows(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 6)
        spec = {"allowlist": [{"game_id": "s02", "athlete_id": "p", "before_hash": "h-s02-p"}]}
        s = features(wh, specs=[spec])
        assert pe.FEATURE_WINDOW_UNUSABLE in s[("s04", "p")].window_reasons[3]
        assert s[("s06", "p")].window_ok(3)                       # s03..s05: clear of s02

    def test_an_unavailable_team_game_is_a_history_gap(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 3)
        balanced_game(wh, "gone", "2026-01-04", a, b)
        with wh.transaction() as c:
            c.execute("DELETE FROM courtgeek_player_games WHERE game_id = 'gone'")
        balanced_game(wh, "s05", "2026-01-05", a, b)
        row(wh, "s05", "p", a, b)
        doc = manifest(unavailable=[{"game_id": "gone", "season": 2026, "season_type": 2}])
        s = features(wh, doc)[("s05", "p")]
        assert pe.FEATURE_HISTORY_GAP in s.window_reasons[3]

    def test_an_identity_omission_is_a_gap_only_for_its_athlete(self, wh):
        chi, other = team(wh, "4"), team(wh, "9")
        series(wh, chi, other, "5107156", 3)
        series(wh, chi, other, "teammate", 3)
        balanced_game(wh, "omit", "2026-01-04", chi, other)
        row(wh, "omit", "teammate", chi, other)
        balanced_game(wh, "s05", "2026-01-05", chi, other)
        row(wh, "s05", "5107156", chi, other)
        row(wh, "s05", "teammate", chi, other)
        omissions = [{"game_id": "omit", "team_espn_id": "4", "source_label": "Olbrich",
                      "reason": "participation_unconfirmed"}]
        s = features(wh, manifest(omissions=omissions))
        assert pe.FEATURE_HISTORY_GAP in s[("s05", "5107156")].window_reasons[3]
        assert s[("s05", "teammate")].window_ok(3)
        dnp_only = [{**omissions[0], "reason": "did_not_play"}]
        assert features(wh, manifest(omissions=dnp_only))[("s05", "5107156")].window_ok(3)


class TestIdentityAndTrades:
    def test_a_traded_player_keeps_each_games_team(self, wh, pair):
        a, b = pair
        c = team(wh, "3")
        series(wh, a, b, "p", 3)                        # with team a
        for i in (4, 5):
            balanced_game(wh, f"s{i:02d}", f"2026-01-{i:02d}", c, b)
            row(wh, f"s{i:02d}", "p", c, b)            # traded to c
        s = features(wh)[("s05", "p")]
        assert s.features["team_id"] == float(c)
        assert s.features["team_changed_l10"] == 1.0 and s.features["games_with_team"] == 1.0
        assert s.features["appearances_l3"] == 3.0     # history follows the athlete, not the team

    def test_identity_is_the_athlete_id_not_the_name(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p1", 4)
        series(wh, a, b, "p2", 1, start=4)             # same display name, different athlete
        s = features(wh)
        assert s[("s04", "p2")].window_reasons[3] == [pe.INSUFFICIENT_HISTORY]
        assert s[("s04", "p1")].window_ok(3)


class TestBannedFields:
    @pytest.mark.parametrize("name", ["pts", "minutes", "starter", "home_score", "spread_home",
                                      "target_pts", "pts_l4_mean", "opponent_pts_tonight"])
    def test_banned_or_unknown_names_are_refused(self, name):
        with pytest.raises(pf.LeakageError):
            pf.assert_feature_names_safe([name])

    def test_every_built_feature_is_allowed(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 4)
        for s in features(wh).values():
            pf.assert_feature_names_safe(s.features)
            assert not set(s.features) & pf.BANNED_FEATURES


class TestSplits:
    def _samples(self, wh, pair):
        a, b = pair
        series(wh, a, b, "p", 12)
        return sorted(features(wh).values(), key=lambda s: s.start)

    def test_whole_games_go_to_one_split_with_an_embargo(self, wh, pair):
        samples = self._samples(wh, pair)
        splits = pf.chronological_split(samples, train_end=dt.datetime(2026, 1, 6, tzinfo=UTC),
                                        validation_end=dt.datetime(2026, 1, 9, tzinfo=UTC))
        days = {k: sorted({s.start.day for s in v}) for k, v in splits.items()}
        assert days == {"train": [1, 2, 3, 4, 5], "validation": [7, 8], "test": [10, 11, 12]}

    def test_overlap_is_refused(self, wh, pair):
        samples = self._samples(wh, pair)
        with pytest.raises(pf.LeakageError):
            pf.assert_disjoint({"train": samples[:6], "validation": samples[5:]})


class TestReport:
    def test_the_report_is_deterministic_and_read_only(self, wh, pair, tmp_path):
        a, b = pair
        series(wh, a, b, "p", 4, minutes=240.0)
        with wh.transaction() as c:                    # every side reconciles with its score
            c.execute("UPDATE games SET home_score = (SELECT SUM(pts) FROM courtgeek_player_games p "
                      "WHERE p.game_id = games.game_id AND p.team_id = games.home_team_id)")
        wh.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        wh.close()
        path = tmp_path / "w.sqlite"
        before = report.file_sha256(path)
        first = report.build_report(path, manifest(), [])
        assert json.dumps(first, sort_keys=True) == json.dumps(report.build_report(path, manifest(), []), sort_keys=True)
        assert report.file_sha256(path) == before
        assert first["targets"]["pts"]["eligible_rows"] == 8      # 4 for p, 4 for the opponents

    def test_the_olbrich_attribution_matches_the_manifest_evidence(self):
        manifest_doc = json.loads(report.v.COVERAGE_MANIFEST.read_text())
        olbrich = [e for e in manifest_doc["reconciliation_exceptions"] if e["reason"] == "olbrich_unattributed_line"]
        assert len(olbrich) == 17
        assert all(any("athlete 5107156" in ev["detail"] for ev in e["evidence"]) for e in olbrich)
        assert pe.IDENTITY_OMISSION_ATHLETES == {("4", "Olbrich"): "5107156"}
