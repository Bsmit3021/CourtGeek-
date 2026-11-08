"""Which stored player observations may be used to train player models.

Read-only and deterministic: the same warehouse, manifest and correction
specs always give the same verdicts. Nothing here writes.

Targets
-------
`participation` (played = 1, DNP = 0), `minutes`, `pts`, `reb`, `ast`.
The four value targets are conditional on an appearance; participation is
what predicts the appearance.

Row rules (each exclusion carries a reason code)
-----------------------------------------------
- NON_FRANCHISE_GAME   All-Star and exhibition sides are not NBA games:
                       excluded from every target and from feature history.
- DID_NOT_PLAY         A DNP row is a participation label of 0; it has no
                       value targets. It is never read as a zero.
- MISSING_STATISTIC    A played row with a NULL statistic loses only that
                       statistic's target. NULL is never read as zero.
- ZERO_MINUTE_UNVERIFIED  A played row with 0 minutes is genuine only when it
                       is in the verified baseline (game:athlete:hash). A
                       baseline row is fully eligible: its zeros are observed.
- PENDING_CORRECTION   The row's hash is the superseded "before" hash of a
                       reviewed correction spec: its values are known wrong
                       until production is corrected. Value targets excluded
                       and the row is unusable as feature history. Once
                       production holds the corrected hash it is eligible.
- TEAM_GAME_EXCEPTION_OPEN  The team side has an open reconciliation exception
                       (known_unresolved, provider_inconsistency): the player
                       lines do not reconcile with the team total, so value
                       targets are excluded for that side only. The rows stay
                       usable as history: each line was checked against ESPN
                       and the defect is a missing teammate line or a bad
                       totals row, not a wrong value. The opponent side is
                       unaffected.
- TEAM_GAME_UNRECONCILED  Unexplained, mismatched or regressed: the same, but
                       the cause is unknown, so the rows are also unusable as
                       history.

Participation stays eligible for every franchise row: whether a listed
player appeared is not what any of these defects get wrong.

Feature-window rules (per sample, per window length)
----------------------------------------------------
- FEATURE_HISTORY_GAP  An appearance that is not stored may fall inside the
                       window: an unavailable game of the player's team, or
                       an identity omission attributed to this athlete.
- FEATURE_WINDOW_UNUSABLE  The window contains an unusable row.
- INSUFFICIENT_HISTORY Fewer prior appearances than the window length.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

TARGETS = ("participation", "minutes", "pts", "reb", "ast")
VALUE_TARGETS = ("minutes", "pts", "reb", "ast")

NON_FRANCHISE_GAME = "non_franchise_game"
DID_NOT_PLAY = "did_not_play"
MISSING_STATISTIC = "missing_statistic"
ZERO_MINUTE_UNVERIFIED = "zero_minute_unverified"
PENDING_CORRECTION = "pending_correction"
TEAM_GAME_EXCEPTION_OPEN = "team_game_exception_open"
TEAM_GAME_UNRECONCILED = "team_game_unreconciled"
FEATURE_HISTORY_GAP = "feature_history_gap"
FEATURE_WINDOW_UNUSABLE = "feature_window_unusable"
INSUFFICIENT_HISTORY = "insufficient_history"

ROW_REASONS = (NON_FRANCHISE_GAME, DID_NOT_PLAY, MISSING_STATISTIC, ZERO_MINUTE_UNVERIFIED,
               PENDING_CORRECTION, TEAM_GAME_EXCEPTION_OPEN, TEAM_GAME_UNRECONCILED)
WINDOW_REASONS = (FEATURE_HISTORY_GAP, FEATURE_WINDOW_UNUSABLE, INSUFFICIENT_HISTORY)

#: Exception outcomes whose rows are still trustworthy one by one.
OPEN_EXPLAINED = {"known_unresolved", "provider_inconsistency"}
#: Outcomes with an unknown cause.
UNRECONCILED = {"unexplained", "mismatched", "regressed"}

#: Identity omissions name a box-score label, not an athlete. The attribution
#: is the reconciliation evidence (ESPN game log for athlete 5107156).
IDENTITY_OMISSION_ATHLETES = {("4", "Olbrich"): "5107156"}

ROOT = Path(__file__).resolve().parents[3]
CORRECTIONS_DIR = ROOT / "backend/data/corrections"


@dataclass(frozen=True)
class Observation:
    game_id: str
    athlete_id: str
    team_id: int
    opponent_team_id: Optional[int]
    team_espn_id: str
    date_utc: str
    season: int
    season_type: int
    did_not_play: bool
    minutes: Optional[float]
    pts: Optional[float]
    reb: Optional[float]
    ast: Optional[float]
    source_hash: str
    franchise_game: bool


@dataclass
class RowVerdict:
    observation: Observation
    reasons: Dict[str, List[str]] = field(default_factory=dict)   # target -> codes
    usable_history: bool = True
    team_game_status: Optional[str] = None

    def eligible(self, target: str) -> bool:
        return not self.reasons.get(target)

    def exclude(self, targets: Iterable[str], code: str) -> None:
        for t in targets:
            codes = self.reasons.setdefault(t, [])
            if code not in codes:
                codes.append(code)


@dataclass
class Context:
    """Everything the rules read besides the player rows."""
    team_game_status: Dict[Tuple[str, str], str]          # (game, team espn) -> outcome
    pending_hashes: Set[Tuple[str, str, str]]             # (game, athlete, before hash)
    zero_minute_baseline: Set[str]                        # game:athlete:hash
    unavailable_games: List[Dict[str, Any]]               # game rows: id, date, teams, season(_type)
    omitted_appearances: Dict[str, List[str]]             # athlete -> game ids


def load_correction_specs(directory: Path = CORRECTIONS_DIR) -> List[Dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted(Path(directory).glob("*/spec.json"))]


def load_observations(conn) -> List[Observation]:
    rows = conn.execute(
        """
        SELECT p.game_id, p.athlete_id, p.team_id, p.opponent_team_id, t.espn_id AS team_espn_id,
               p.date_utc, p.season, p.season_type, p.did_not_play, p.minutes, p.pts, p.reb, p.ast,
               p.source_hash,
               (home.conference IS NOT NULL AND away.conference IS NOT NULL) AS franchise_game
          FROM courtgeek_player_games p
          JOIN games g ON g.game_id = p.game_id
          JOIN teams t ON t.team_id = p.team_id
          JOIN teams home ON home.team_id = g.home_team_id
          JOIN teams away ON away.team_id = g.away_team_id
         WHERE p.provider = 'espn'
         ORDER BY p.athlete_id, p.date_utc, p.game_id
        """
    ).fetchall()
    return [Observation(str(r["game_id"]), str(r["athlete_id"]), int(r["team_id"]),
                        None if r["opponent_team_id"] is None else int(r["opponent_team_id"]),
                        str(r["team_espn_id"]), r["date_utc"], int(r["season"]), int(r["season_type"]),
                        bool(r["did_not_play"]), r["minutes"], r["pts"], r["reb"], r["ast"],
                        r["source_hash"], bool(r["franchise_game"])) for r in rows]


def build_context(conn, manifest: Dict[str, Any], specs: Sequence[Dict[str, Any]],
                  reconcile=None) -> Context:
    """`reconcile(conn, exceptions)` defaults to the integrity validator's."""
    if reconcile is None:
        import sys
        sys.path.insert(0, str(ROOT / "backend/scripts"))
        import validate_warehouse_integrity as v
        index, _problems = v._exception_index(manifest, conn)
        findings, _, _ = v.reconcile_team_games(conn, index)
    else:
        findings = reconcile(conn, manifest)
    status = {(f.game_id, f.team_espn_id): f.classification for f in findings}

    pending = {(a["game_id"], a["athlete_id"], a["before_hash"]) for s in specs for a in s["allowlist"]}

    unavailable = []
    for entry in manifest.get("unavailable_games", []):
        g = conn.execute("SELECT game_id, date_utc, season, season_type, home_team_id, away_team_id "
                         "FROM games WHERE game_id = ?", (entry["game_id"],)).fetchone()
        if g is not None:
            unavailable.append(dict(g))

    omitted: Dict[str, List[str]] = defaultdict(list)
    for o in manifest.get("identity_omissions", []):
        athlete = IDENTITY_OMISSION_ATHLETES.get((str(o["team_espn_id"]), o["source_label"]))
        # A confirmed DNP is not a missing appearance; an unconfirmed line may be one.
        if athlete and o["reason"] != "did_not_play":
            omitted[athlete].append(str(o["game_id"]))
    return Context(status, pending, set(manifest.get("verified_zero_minute_appearances", [])),
                   unavailable, dict(omitted))


def evaluate_rows(observations: Sequence[Observation], ctx: Context) -> List[RowVerdict]:
    verdicts = []
    for o in observations:
        v = RowVerdict(o)
        if not o.franchise_game:
            v.exclude(TARGETS, NON_FRANCHISE_GAME)
            v.usable_history = False
            verdicts.append(v)
            continue
        if o.did_not_play:
            v.exclude(VALUE_TARGETS, DID_NOT_PLAY)
        else:
            for stat in VALUE_TARGETS:
                if getattr(o, stat) is None:
                    v.exclude([stat], MISSING_STATISTIC)
            if o.minutes == 0 and f"{o.game_id}:{o.athlete_id}:{o.source_hash}" not in ctx.zero_minute_baseline:
                v.exclude(VALUE_TARGETS, ZERO_MINUTE_UNVERIFIED)
                v.usable_history = False
        if (o.game_id, o.athlete_id, o.source_hash) in ctx.pending_hashes:
            v.exclude(VALUE_TARGETS, PENDING_CORRECTION)
            v.usable_history = False
        status = ctx.team_game_status.get((o.game_id, o.team_espn_id))
        v.team_game_status = status
        if status in OPEN_EXPLAINED:
            v.exclude(VALUE_TARGETS, TEAM_GAME_EXCEPTION_OPEN)
        elif status in UNRECONCILED:
            v.exclude(VALUE_TARGETS, TEAM_GAME_UNRECONCILED)
            v.usable_history = False
        verdicts.append(v)
    return verdicts


def unknown_appearances(observations: Sequence[Observation], ctx: Context) -> Dict[str, List[Tuple[str, str]]]:
    """athlete -> [(date_utc, game_id)] of appearances that may exist but are not stored.

    An unavailable game counts for every athlete stored for either team in the
    same season and season type, since nothing says who played.
    """
    out: Dict[str, Set[Tuple[str, str]]] = defaultdict(set)
    roster: Dict[Tuple[int, int, int], Set[str]] = defaultdict(set)
    dates = {}
    for o in observations:
        roster[(o.team_id, o.season, o.season_type)].add(o.athlete_id)
        dates[o.game_id] = o.date_utc
    for g in ctx.unavailable_games:
        for team in (g["home_team_id"], g["away_team_id"]):
            for athlete in roster.get((int(team), int(g["season"]), int(g["season_type"])), ()):
                out[athlete].add((g["date_utc"], str(g["game_id"])))
    for athlete, games in ctx.omitted_appearances.items():
        for game_id in games:
            if game_id in dates:
                out[athlete].add((dates[game_id], game_id))
    return {a: sorted(v) for a, v in out.items()}
