# Player ML training eligibility (WP-D.4C Task 4)

Policy, safeguards and the generated eligibility report for player models of
participation, minutes, PTS, REB and AST. No model is trained here.

- Policy and checks: `backend/services/data/player_eligibility.py`
- Leakage-safe features and splits: `backend/services/data/player_features.py`
- Report: `python -m backend.scripts.report_training_eligibility --read-only PATH --markdown OUT.md --json OUT.json`
- Tests: `backend/tests/test_player_eligibility.py`

Everything reads the warehouse immutable and query-only. Verdicts are a pure
function of the warehouse, the coverage manifest and the correction specs.

## Policy

Value targets (minutes, PTS, REB, AST) are conditional on an appearance.
Participation (played 1, DNP 0) predicts the appearance.

| Reason code | Applies when | Targets excluded | Usable as history |
|---|---|---|---|
| `non_franchise_game` | Either side is not a franchise (All-Star, exhibitions) | All | No |
| `did_not_play` | DNP row. A participation label of 0, never a zero stat line | Value targets | Not an appearance |
| `missing_statistic` | Played row with a NULL stat | That stat only | Yes |
| `zero_minute_unverified` | Played, 0 minutes, and `game:athlete:hash` not in the verified baseline | Value targets | No |
| `pending_correction` | Row hash is a correction spec's superseded `before_hash` | Value targets | No |
| `team_game_exception_open` | Team side is `known_unresolved` or `provider_inconsistency` | Value targets, that side only | Yes |
| `team_game_unreconciled` | Team side is `unexplained`, `mismatched` or `regressed` | Value targets | No |

- **Verified zeros are kept.** A baseline zero-minute appearance is fully
  eligible, because its zeros are observed values.
- **Participation stays eligible** for every franchise row. Whether a listed
  player appeared is not what any of these defects get wrong.
- **Self-healing.** Exclusions follow the live data, not a frozen list:
  - Once production holds a corrected hash, `pending_correction` no longer
    applies.
  - Once a team-game reconciles (a `stale` or `resolved` outcome), the
    team-side rule stops too. Run against the D2 candidate, 37 more played
    rows become eligible.
- **D2:** the seven rows still holding their pre-correction values are
  excluded (`pending_correction`), and so are the three DET, IND and PHX
  sides (`team_game_exception_open`). The two MEM rows in game 401909927 are
  excluded by hash, even though MEM's totals net to zero.
- **Olbrich, the 17 CHI team-games:**
  - Teammates' value targets are excluded on those sides only, because the
    sides don't reconcile.
  - Their rows stay usable as history: each line matches ESPN, and the
    defect is Olbrich's missing line.
  - Olbrich (athlete `5107156`, attributed through the ESPN game-log evidence)
    gets a history gap wherever his 22 unconfirmed lines fall. His 11
    confirmed DNPs are not gaps.
- **Provider inconsistency, 401704652 NO and POR:** value targets are excluded
  on both sides. The rows stay usable as history, because play-by-play
  verifies the player lines and the defect is ESPN's totals row.
- **Unavailable games (4 playoff games):** these have no rows, so nothing is
  excluded as a target. Every athlete stored for either team in that season
  and season type gets a history gap at that date, because nothing says who
  played.

### Feature-window codes (per sample, per L3/L5/L10)
- `feature_history_gap`: the window may include an appearance that isn't stored.
- `feature_window_unusable`: the window contains an unusable row.
- `insufficient_history`: there are fewer prior appearances than the window length.

## Leakage safeguards

| Risk | Safeguard | Test |
|---|---|---|
| Target-game stats as features | Features never read the target row's statistics, participation, starter or ejection flags. `BANNED_FEATURES` covers those, all score and box-score fields, closing-market fields and bookkeeping. Every name must also match an explicit allowlist | Changing the target game and all future games leaves features unchanged; banned and unknown names are refused |
| Future games in L3/L5/L10 | Windows take appearances strictly before the target, ordered by start time | Exact window means; future-invariance |
| Postgame info used as pregame context | A prior game is usable only once `start + 4h <= cutoff` | A game still in progress at the cutoff isn't read |
| Cutoff timestamps | The cutoff defaults to tip-off and may only be earlier. A later cutoff raises `LeakageError` | Late cutoff refused |
| Train/validation/test overlap | `chronological_split` puts whole games in one split by start time with a 1-day embargo. `assert_disjoint` checks games, samples and date order | Embargo test; overlap refused |
| Trades and team identity | History follows `athlete_id`. Each game keeps its own `team_id`. The target team is this game's team. `team_changed_l10` and `games_with_team` are exposed | Traded-player test; same name with a different id |

**Residual risk, documented.** Values are the warehouse's current values,
which may include a provider correction made after the game. `observed_at`
is a local ingest clock, and backfilled seasons were ingested long after
they were played, so the database can't reconstruct what was known on the
day. Corrections are rare (8 archived rows in 73,448) and affect only
post-game box scores.

## Report: production `a550d5df…` (decompressed `8d54345b…`)


Warehouse `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`, 73,448 observations (73,323 in franchise games), 2024-10-22 to 2026-11-07.

### Eligible rows by target

| Target | Eligible | Excluded | With full L3 / L5 / L10 window | Excluded by reason |
|---|---|---|---|---|
| participation | 73,323 | 125 | 69,436 / 67,314 / 62,556 | non_franchise_game 125 |
| minutes | 59,638 | 13,810 | 57,172 / 55,648 / 52,201 | did_not_play 13,460, non_franchise_game 125, pending_correction 7, team_game_exception_open 258 |
| pts | 59,638 | 13,810 | 57,172 / 55,648 / 52,201 | did_not_play 13,460, non_franchise_game 125, pending_correction 7, team_game_exception_open 258 |
| reb | 59,638 | 13,810 | 57,172 / 55,648 / 52,201 | did_not_play 13,460, non_franchise_game 125, pending_correction 7, team_game_exception_open 258 |
| ast | 59,638 | 13,810 | 57,172 / 55,648 / 52,201 | did_not_play 13,460, non_franchise_game 125, pending_correction 7, team_game_exception_open 258 |

### Feature windows

| Window | Samples | Usable | Flagged by reason |
|---|---|---|---|
| L3 | 73,323 | 69,436 | feature_history_gap 406, feature_window_unusable 3, insufficient_history 3,478 |
| L5 | 73,323 | 67,314 | feature_history_gap 537, feature_window_unusable 3, insufficient_history 5,469 |
| L10 | 73,323 | 62,556 | feature_history_gap 772, feature_window_unusable 3, insufficient_history 9,993 |

### Coverage

| Season | Rows | Played | DNP | First | Last |
|---|---|---|---|---|---|
| 2025 play-in | 159 | 130 | 29 | 2025-04-15 | 2025-04-19 |
| 2025 playoffs | 2,414 | 1,804 | 610 | 2025-04-19 | 2025-06-23 |
| 2025 regular | 32,594 | 26,376 | 6,218 | 2024-10-22 | 2025-04-13 |
| 2026 play-in | 169 | 126 | 43 | 2026-04-14 | 2026-04-18 |
| 2026 playoffs | 2,296 | 1,846 | 450 | 2026-04-18 | 2026-06-14 |
| 2026 regular | 32,248 | 26,708 | 5,540 | 2025-10-21 | 2026-04-13 |
| 2027 regular | 3,568 | 2,981 | 587 | 2026-10-20 | 2026-11-07 |

Minutes on 59,863 played franchise rows: 59,637 positive, 226 verified zero, 0 unverified zero, 0 missing.

### Impact of unresolved cases

```json
{
  "d2_pending_correction_rows": {
    "rows": 7,
    "value_targets_excluded": 7,
    "team_games": 4,
    "later_samples_with_unusable_window": {
      "L3": 3,
      "L5": 3,
      "L10": 3
    }
  },
  "d2_team_sides": {
    "rows": 40,
    "value_targets_excluded": 40,
    "team_games": 3,
    "later_samples_with_unusable_window": {
      "L3": 1,
      "L5": 1,
      "L10": 1
    }
  },
  "olbrich_team_sides": {
    "rows": 190,
    "value_targets_excluded": 190,
    "team_games": 17,
    "later_samples_with_unusable_window": {
      "L3": 0,
      "L5": 0,
      "L10": 0
    }
  },
  "provider_inconsistency_sides": {
    "rows": 28,
    "value_targets_excluded": 28,
    "team_games": 2,
    "later_samples_with_unusable_window": {
      "L3": 0,
      "L5": 0,
      "L10": 0
    }
  },
  "olbrich_own_samples_with_history_gap": {
    "L3": 3,
    "L5": 7,
    "L10": 12
  },
  "unavailable_games": 4,
  "samples_with_history_gap": {
    "L3": 406,
    "L5": 537,
    "L10": 772
  }
}
```

The baseline holds 227 zero-minute appearances. 226 are in franchise games and
eligible. The 227th (game 401752957, Team Chuck v Team Shaq) is an All-Star row,
excluded as `non_franchise_game`, and remains in the baseline.

## Remaining blockers for model training

1. **D2 isn't promoted.** That excludes 37 played rows, which come back once it is.
2. **Olbrich's 17 team-games:** 190 rows lose their value targets until the supplementary rows are decided.
3. **No as-of snapshots.** Feature values may include later provider corrections (residual risk above).
4. **The validation checks aren't in the daily workflow**, so a new discrepancy is caught only when the report is run.
5. **Short history:** about 2.1 seasons (since 2024-10-22). Samples with a full L10 window total 52,201 per value target, across all season types.
6. **The split boundaries aren't chosen yet.** That's a modelling decision, with an embargo required.
