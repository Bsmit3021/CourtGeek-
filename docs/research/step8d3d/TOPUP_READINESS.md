# Step 8D.3D: read-only warehouse freshness top-up, readiness (RESEARCH_ONLY, dry run)

**Verdict: the top-up works and is safe on a temporary copy.** It fixes stale history when the missing games pass the project's own validator, and refuses everything else. On real data, one of two missing games was quarantined by the existing reconciliation check. So recovery is partial until those quarantines are reviewed (section 5). Nothing touches the production warehouse.

## 1. Design (reuses existing code; no new ingestion logic)
| Step | Code reused |
|---|---|
| Base verification | `validate_warehouse_integrity.run_checks` + `run_player_checks` (all checks, with the real coverage manifest); SHA-256 check against the verified research snapshot |
| ESPN-to-warehouse team map | `teams.espn_id`, required to be one-to-one; unmapped teams are refused |
| Completed-game list | ESPN team schedules (8D.3C `schedule_games`) for the two game teams; only franchise games with start + 4 h ≤ cutoff; the target game, games in progress and postponed games are excluded |
| `games` row | `ESPNLoader.parse_event` / `load_events` (as `build_warehouse`); odds fields are stripped first; `fetched_at` = source retrieval time |
| Player rows | `parse_box_score` → `ingest_box_score(fetched_at = observed_at = retrieval time)` → the reconcile rule from `backfill_player_logs` |
| Per-game gate | Each game is applied to a throwaway **stage** copy, which must pass the full validator, plus foreign keys, duplicate keys, team/opponent identity, the lag/target leakage rule, and no **new unverified zero-minute** rows. The existing validator only *reports* those, so the top-up adds this rule. Only a passing stage replaces the temp copy |
| Refused, never guessed | Not final; no coverage; summary for the wrong game; ingest that would UPDATE existing rows or inserts nothing; a games row whose source values changed; partial existing rows (one team only); unmapped or mismatched teams; any validator failure. Each case is **quarantined** with a reason, and the temp copy is left as it was |
| Final gate | The whole temp copy is validated again, made read-only (0444), and the base SHA is re-checked |

**Record** (`topup_record_<sha>.json`, immutable):
- the base and temp warehouse SHA-256s;
- the feature cutoff and the history lag;
- the plan for every required game (present, absent, games_row_only, partial, unmapped, team_mismatch);
- unsettled games;
- added games and player-row counts;
- quarantines with reasons;
- per-game ESPN payload SHA-256s and retrieval times;
- the base and final validation results.

**Separation from model hashes:** the 8D.3C prediction record carries `runtime.topup` (base SHA, temp SHA and top-up record SHA) separately from `frozen_models`, which holds the training-artifact hashes. A topped-up warehouse is never expected to equal the training warehouse.

**Code:**
- `backend/services/research/warehouse_topup.py`
- `backend/scripts/research_warehouse_topup.py`, with two modes:
  - `capture` records real ESPN sources to a fixture directory (scratch only);
  - `run` replays them offline: inference before (evaluated, not written), then the top-up, then inference after (written).

## 2. Demonstration on real data, replayed offline
- **Target:** game 401909957, DEN at HOU, tip-off 2026-11-10 01:30Z.
- **Base:** the verified research warehouse `8d54345b…`, whose last game is 2026-11-07 03:00Z.
- **Sources:** captured once from ESPN on 2026-11-09 at about 00:36Z; the replay reads only those files.

| | Before top-up (base) | After top-up (temp) |
|---|---|---|
| Freshness, HOU / DEN | missing / missing | missing / **usable** |
| Candidates | 34 | 34 |
| With any prediction | **0** | **7** (DEN: P(play) and minutes) |
| With PTS/REB/AST | 0 | 0 (the HOU opponent history is still missing) |
| Abstained | 34 (`own_team_history_missing` ×34) | 27 |

**Abstentions after the top-up:**
- `own_team_history_missing` ×17: HOU;
- `feature_history_gap` ×10: DEN players whose last 10 games include 401869402 (2026-05-01). The coverage manifest lists that game as unavailable, and the same rule applied in training;
- `insufficient_history` ×3, for conditional predictions;
- `stats_abstained:opponent_history_missing` ×4.

**The two missing games:**

| Game | Team | Result | Detail |
|---|---|---|---|
| 401909938 | DEN | **added** | games row + 28 player rows; 0 coverage gaps; 0 identity omissions |
| 401909943 | HOU | **quarantined** | `team_rebounds_assists`: the rebounds/assists against team totals don't reconcile (the existing check) |

**Top-up identifiers:**
- Base SHA: `8d54345b…`, unchanged before and after both runs.
- Temp SHA: `d0d3e1f2…`, the same on two independent runs (deterministic).
- Top-up record: `4ea4e506…`.

**Prediction record:** `predictions/401909957/dry_run/20261109T003657Z.json` in scratch. A second run refused to write another record for the same snapshot.

**Runtime:** about 1.8 s for warehouse load and the "before" inference, 2.7 s for the top-up (2 games, with stage validation), and 6.2 s in total. Capture took about 15 GETs: 9 team schedules, 2 scoreboards, 2 summaries, plus the snapshot.

## 3. Deterministic tests (14, in `test_player_pipeline_readiness.py`, research CI job)
The tests use a small synthetic warehouse that passes the real validator. The missing game is the committed real ESPN summary fixture `401909876`, remapped onto the synthetic teams.

| Requirement | Test |
|---|---|
| Missing game planned and added; final validation ok | `test_base_validates_and_missing_game_is_planned` (1 game, 28 rows) |
| Production base unchanged | `test_production_base_is_unchanged` (SHA and mtime) |
| Temp database integrity, read-only, no odds, source `fetched_at` | `test_temp_copy_is_read_only_validated_and_has_no_odds` |
| Idempotent and deterministic | `test_idempotent_and_deterministic` (same temp SHA and record SHA; rerun into the same directory; no extra rows) |
| Base SHA mismatch refused | `test_base_sha_mismatch_and_bad_base_are_refused` |
| Back-to-back game inside the 4-hour lag | `test_back_to_back_game_inside_the_lag_is_not_required` |
| Target and unsettled games never ingested | `test_target_and_unsettled_games_are_never_ingested` |
| Incorrect ESPN team mapping | `test_incorrect_team_mapping_is_quarantined` |
| Missing source; partially available game | `test_missing_source_and_partial_rows_are_quarantined_not_inferred` |
| Reconciliation failure | `test_reconciliation_failure_is_quarantined` (temp SHA = base SHA) |
| Source-data change | `test_source_data_change_for_existing_game_is_refused` |
| Duplicate observations | `test_duplicate_observations_are_not_created` |
| New ambiguous zero-minute row | `test_new_unverified_zero_minute_rows_are_quarantined` |
| Abstention, then recovery | `test_inference_abstains_then_recovers_after_verified_topup` (0 predicted → both teams usable and predicted) |

## 4. Verification
| Check | Result |
|---|---|
| Research suite (LightGBM required) | **145 passed** |
| Full backend suite | **1,308 passed** (the 1 existing warning) |
| Research warehouse copy | `8d54345b…`, unchanged |
| Local `backend/data/warehouse.sqlite` | untouched (34,205,696 bytes, Oct 28) |
| Tracked research artifacts changed | 0; the 8D.1 artifact hashes verify; the verdict is still INCONCLUSIVE |
| `git diff --check` | clean |

## 5. Limitations
- **Quarantine needs review.** A game that fails an existing reconciliation check, such as HOU 401909943, can only be used after the same review production uses: adding an entry to the coverage manifest. The top-up never edits the manifest. Until that review, the affected team, and its opponents' PTS/REB/AST, abstain.
- **The historical unavailable-game rule** (401869402) blocks 10 DEN players until enough new games roll it out of their last-10 window. This is intended and the same as training.
- **Games are re-fetched today.** Values are as ESPN publishes them now, not as known on the night. That matches the existing backfill's limitation.
- **Earlier teams of traded players aren't topped up.** The 8D.3C gate checks those teams only up to the player's last listing there, and abstains if that history is missing.
- **Scoreboard dates are US local.** Capture tries the UTC date, then the day before.
- **The synthetic test scope skips one check.** It omits the 30-franchise `conference_cover` check and uses its own zero-minute baseline. Production runs use the full validator and manifest unchanged.

## 6. Remaining operational blockers
1. **A quarantine-review workflow** so reconciliation exceptions can be approved: the human-reviewed coverage manifest process.
2. **A source for a current verified base warehouse in CI.** The local warehouse is stale, and the research copy is from 2026-11-07.
3. **Wiring it in:** capture → top-up → inference in the 8D.3B workflow (still inactive), with fixtures kept as private run artifacts.
4. **The carried-over blockers:** ESPN source-use review (now including raw summaries in the private fixture cache), the Actions budget, and the research branch.
