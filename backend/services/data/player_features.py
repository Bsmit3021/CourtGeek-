"""Leakage-safe pregame features and splits for player models.

Every feature for a sample comes from (a) the athlete's own rows for games
that had finished before the sample's cutoff, or (b) context known before
tip-off: the athlete's team and opponent for this game, home or away, season
type and days of rest. Nothing reads the target row's statistics, its
participation, its starter or ejection flags, or any game result.

Safeguards
----------
- `cutoff` defaults to the target game's scheduled start and may only be
  earlier. A prior game is usable only once `start + POSTGAME_LAG <= cutoff`,
  so a game still in progress at the cutoff is never read.
- Windows (L3/L5/L10) count appearances strictly before the target, ordered
  by start time; DNP rows are not appearances. A window that may contain an
  unstored appearance, or that contains an unusable row, is flagged per
  length rather than silently shortened or stretched.
- Identity is `athlete_id`, never a name. Team is the row's own `team_id` for
  each game, so a traded player's history keeps the team he played for and
  the target's team is this game's team, not today's roster.
- Feature names are checked against BANNED_FEATURES and a naming allowlist.
- `chronological_split` assigns whole games to one split by start time, with
  an embargo between splits, and `assert_disjoint` proves no game, sample
  or date range is shared.

Residual, documented: values are the warehouse's current (possibly
provider-corrected) values. `observed_at` is a local ingest clock, and
backfilled seasons were ingested long after their games, so it cannot
reconstruct what was known on the day. Corrections are rare (8 archived
rows in 73,448) and only change post-game box-score values.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from backend.services.data.player_eligibility import (
    FEATURE_HISTORY_GAP, FEATURE_WINDOW_UNUSABLE, INSUFFICIENT_HISTORY, VALUE_TARGETS, RowVerdict,
)

WINDOWS = (3, 5, 10)
#: A game is over, and its box score usable, no earlier than this after tip-off.
POSTGAME_LAG = dt.timedelta(hours=4)

#: Never a feature: the target row's own observation and bookkeeping, and
#: every game outcome or post-game market value.
BANNED_FEATURES = frozenset({
    "minutes", "pts", "reb", "ast", "did_not_play", "dnp_reason", "starter", "ejected",
    "participation", "source", "source_hash", "observed_at", "fetched_at", "source_line_count",
    "home_score", "away_score", "overtimes", "attendance", "margin", "winner",
    *(f"{side}_q{q}" for side in ("home", "away") for q in (1, 2, 3, 4)),
    *(f"{side}_{s}" for side in ("home", "away") for s in (
        "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "reb", "ast",
        "stl", "blk", "tov", "pf")),
    "ml_home", "ml_away", "spread_home", "total_points", "odds_provider",
})
_ALLOWED = re.compile(r"^(?:(?:minutes|pts|reb|ast)_l(?:3|5|10)_mean|appearances_l(?:3|5|10)"
                      r"|dnp_last_10_team_games|listed_last_10|rest_days|is_home|season_type|team_id"
                      r"|opponent_team_id|team_changed_l10|games_with_team)$")


class LeakageError(AssertionError):
    pass


def assert_feature_names_safe(names: Iterable[str]) -> None:
    for name in names:
        if name in BANNED_FEATURES or name.startswith(("target", "label")) or not _ALLOWED.match(name):
            raise LeakageError(f"feature {name!r} is banned or not on the allowlist")


def parse_time(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


@dataclass
class Sample:
    game_id: str
    athlete_id: str
    start: dt.datetime
    cutoff: dt.datetime
    features: Dict[str, Optional[float]] = field(default_factory=dict)
    window_reasons: Dict[int, List[str]] = field(default_factory=dict)

    def window_ok(self, n: int) -> bool:
        return not self.window_reasons.get(n)


def build_features(verdicts: Sequence[RowVerdict], home_team: Dict[str, int],
                   unknown: Dict[str, List[Tuple[str, str]]], *,
                   cutoffs: Optional[Dict[Tuple[str, str], dt.datetime]] = None) -> List[Sample]:
    """One sample per franchise row, features from strictly earlier finished games.

    `home_team` maps game_id -> home team_id (pregame-known). `unknown` maps
    athlete -> [(date_utc, game_id)] appearances that may exist but are not stored.
    """
    by_athlete: Dict[str, List[RowVerdict]] = defaultdict(list)
    for v in verdicts:
        by_athlete[v.observation.athlete_id].append(v)
    samples: List[Sample] = []
    for athlete, rows in by_athlete.items():
        rows.sort(key=lambda v: (parse_time(v.observation.date_utc), v.observation.game_id))
        history = [v for v in rows if v.observation.franchise_game]
        starts = [parse_time(v.observation.date_utc) for v in history]
        gaps = sorted(parse_time(d) for d, _ in unknown.get(athlete, ()))
        for v in history:
            o = v.observation
            start = parse_time(o.date_utc)
            cutoff = (cutoffs or {}).get((o.game_id, athlete), start)
            if cutoff > start:
                raise LeakageError(f"{o.game_id}/{athlete}: cutoff {cutoff} is after tip-off {start}")
            usable_until = cutoff - POSTGAME_LAG
            prior = [h for h, s in zip(history, starts) if s <= usable_until]
            samples.append(_sample(o, athlete, start, cutoff, prior, gaps, usable_until, home_team))
    samples.sort(key=lambda s: (s.start, s.game_id, s.athlete_id))
    return samples


def _sample(o, athlete, start, cutoff, prior: List[RowVerdict], gaps, usable_until, home_team) -> Sample:
    s = Sample(o.game_id, athlete, start, cutoff)
    appearances = [h for h in prior if not h.observation.did_not_play]
    events = [(parse_time(h.observation.date_utc), h) for h in appearances]
    events += [(g, None) for g in gaps if g <= usable_until]   # an unstored appearance may be here
    events.sort(key=lambda e: e[0], reverse=True)
    for n in WINDOWS:
        window = events[:n]
        reasons = []
        if len(window) < n:
            reasons.append(INSUFFICIENT_HISTORY)
        if any(h is None for _, h in window):
            reasons.append(FEATURE_HISTORY_GAP)
        if any(h is not None and not h.usable_history for _, h in window):
            reasons.append(FEATURE_WINDOW_UNUSABLE)
        s.window_reasons[n] = reasons
        rows = [h.observation for _, h in window if h is not None]
        s.features[f"appearances_l{n}"] = float(len(rows))
        for stat in VALUE_TARGETS:
            values = [getattr(r, stat) for r in rows if getattr(r, stat) is not None]
            s.features[f"{stat}_l{n}_mean"] = sum(values) / len(values) if values else None
    last10 = [h.observation for _, h in events[:10] if h is not None]
    s.features["team_changed_l10"] = float(any(r.team_id != o.team_id for r in last10))
    run = 0
    for h in reversed(prior):
        if h.observation.team_id != o.team_id:
            break
        run += 1
    s.features["games_with_team"] = float(run)
    s.features["dnp_last_10_team_games"] = float(sum(h.observation.did_not_play for h in prior[-10:]))
    s.features["listed_last_10"] = float(len(prior[-10:]))   # box scores listing him, played or DNP
    s.features["rest_days"] = ((start - parse_time(prior[-1].observation.date_utc)).total_seconds() / 86400
                               if prior else None)
    s.features["is_home"] = float(home_team.get(o.game_id) == o.team_id)
    s.features["season_type"] = float(o.season_type)
    s.features["team_id"] = float(o.team_id)
    s.features["opponent_team_id"] = None if o.opponent_team_id is None else float(o.opponent_team_id)
    assert_feature_names_safe(s.features)
    return s


# --------------------------------------------------------------------------- splits


def chronological_split(samples: Sequence[Sample], *, train_end: dt.datetime, validation_end: dt.datetime,
                        embargo: dt.timedelta = dt.timedelta(days=1)) -> Dict[str, List[Sample]]:
    """Whole games by start time: train < train_end <= validation < validation_end <= test.

    Samples inside the embargo after each boundary are dropped, so a window
    cannot straddle a boundary within the same few days.
    """
    if not train_end < validation_end:
        raise ValueError("train_end must precede validation_end")
    out: Dict[str, List[Sample]] = {"train": [], "validation": [], "test": []}
    for s in samples:
        if s.start < train_end:
            out["train"].append(s)
        elif train_end + embargo <= s.start < validation_end:
            out["validation"].append(s)
        elif s.start >= validation_end + embargo:
            out["test"].append(s)
    assert_disjoint(out)
    return out


def assert_disjoint(splits: Dict[str, List[Sample]]) -> None:
    names = [n for n in ("train", "validation", "test") if splits.get(n)]
    games = {n: {s.game_id for s in splits[n]} for n in names}
    keys = {n: {(s.game_id, s.athlete_id) for s in splits[n]} for n in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if games[a] & games[b] or keys[a] & keys[b]:
                raise LeakageError(f"{a} and {b} share games")
            if max(s.start for s in splits[a]) >= min(s.start for s in splits[b]):
                raise LeakageError(f"{a} is not entirely before {b}")
