# Step 8D.3C: frozen pregame inference, readiness (RESEARCH_ONLY, nothing published)

**Verdict: inference works and has been validated, but prospective collection is not ready.** One live dry run produced 31 predictions and 2 abstentions for 33 pregame candidates, before tip-off. The blockers are warehouse freshness on game days, source use, and operations (section 6).

## 1. What was built
- **`backend/services/research/pregame_inference.py`** contains:
  - frozen-model verification against the Step 8D protocol hashes and the frozen feature schemas;
  - an ESPN-to-warehouse team map;
  - a read-only pregame feature assembler;
  - the freshness gate;
  - inference, and immutable, hashed prediction records.
- **`backend/scripts/research_pregame_inference.py`** has two modes:
  - `--validate`: development-validation reproduction; the test split is dropped unread.
  - `--store`: predicts every snapshot that has no record yet, before tip-off only.
- **The assembler reuses the training feature code unchanged** (`player_features._sample`, `opponent_features.features`). A minimal `PregameObservation` stands in for the not-yet-played target game: game ID, team, opponent, season type and scheduled start, with no statistics.
- **Cutoff:** the cutoff is the scheduled tip-off, the original 8B/8C rule, with the 4-hour post-game lag.
- **Records:** `predictions/<game>/<window>/<inferred_at>.json` holds one record per snapshot. It is written with O_EXCL, mode 0444, and a `record_sha256`. A second record for the same snapshot is refused.

## 2. Validation on development data (no test access)
These numbers come from the warehouse copy `8d54345b`. The 6,033 test rows were dropped unread.

| Check | Result |
|---|---|
| Pregame assembler against training features, 19,032 validation rows | **0** feature mismatches, **0** opponent-feature mismatches |
| Participation (8C.3) against stored validation predictions | max abs difference 5.0e-09 |
| Minutes (8C.1), n = 15,132 | 5.0e-07 |
| PTS / REB / AST (8C.2 `l2_full`), n = 15,132 | ≤ 5.0e-07 each |
| Frozen model files against the 8D protocol hashes; inputs against the feature schemas; 4-hour lag | all match |

The output is `docs/research/step8d3c/validation.json`.

## 3. Live dry run (authentic pregame data, scratch storage only)
**The game:** 401909951, MIA at SAC, tip-off 2026-11-09 02:00Z.
- The snapshot was captured at 23:38:06Z (SHA `8d5e15c1…`).
- Inference ran at 23:38:13Z, **141.8 minutes before tip-off**.
- The record is `8b61d560…`.

| | Count |
|---|---|
| Pregame roster candidates | 33 |
| With P(play) | 31 |
| With conditional minutes, PTS, REB and AST | 25 |
| Participation only (not 10 prior appearances, so conditional abstained) | 6 |
| Fully abstained (one `insufficient_history`, one `feature_history_gap`) | 2 |
| Freshness, both teams | usable: neither had played since the warehouse's last game (2026-11-07 03:00Z) |

**ESPN status is carried alongside, never applied.** Two players listed **Out** by ESPN have model P(play) of 0.57 and 0.96 and are flagged `espn_out_but_model_p_play_above_0.5`. The models have no injury input, so these probabilities are box-score-history estimates only.

**A bug found and fixed during the dry run:** the warehouse's `team_id` is not ESPN's team ID (warehouse 14 is LAL, while ESPN 14 is MIA). The first record mapped teams wrongly, and the gate correctly abstained on all 33 players as "stale". The fix is an explicit, one-to-one map through `teams.espn_id`; an unmapped team means abstention. That first record is kept immutable in scratch as evidence.

## 4. Freshness gate
- **The source of completed games** is each team's ESPN schedule, fetched read-only before tip-off. Its games are checked against the warehouse:
  - **missing**: the game is not in `games`;
  - **stale**: it is in `games`, but that team's player rows aren't ingested (the typical back-to-back case);
  - **unknown**: no schedule could be fetched, or the team isn't mapped;
  - **usable**: none of the above.
- **Games inside the 4-hour lag aren't required.** Postponed and cancelled games are ignored.
- **Which predictions abstain:**
  - the player's own team not usable: all of that player's predictions;
  - the opponent not usable: PTS, REB and AST only (the opponent features);
  - a traded player whose earlier team's games up to his last listing there aren't usable: all of that player's predictions.
- **The coverage problem:** the warehouse is refreshed once a day (04:30 UTC). On most game days, the teams that played the night before would be **stale or missing**, and the gate would abstain them. This dry run passed only because neither team had played since the warehouse's last refresh.
- **Supplementary ingest, assessed but not enabled.** A read-only, isolated top-up is feasible: copy the warehouse, then run the existing ESPN summary ingest only for completed games missing from the copy, into the copy. Requirements before enabling it:
  - write only to a copy and never promote it to production;
  - run the same integrity checks;
  - keep the original `fetched_at` and record the copy's SHA in each prediction;
  - pull only games with start + 4 hours before the cutoff.

  It is not built or run here.

## 5. Inputs available before tip-off
- **Available:**
  - the L3/L5/L10 minutes, PTS, REB and AST means and `appearances_l*`;
  - `dnp_last_10_team_games`, `listed_last_10`, `team_changed_l10`, `games_with_team`, `rest_days`;
  - `is_home` and `season_type` (from the ESPN team schedule; it isn't in the snapshot yet);
  - `opp_allowed_*_l10`, the minutes projections and the blend.

  All of these are fresh only if the gate passes.
- **Not available, and none of them invented:**
  - starting lineups, minutes restrictions and the official NBA inactive list;
  - injury status as a model input (none of the frozen models was trained on one).
- **Missing from the snapshot schema:** `season_type`. It should be added in snapshot v3 so the record doesn't depend on a second fetch.

## 6. Remaining blockers before prospective collection
1. **Warehouse freshness on game days.** Either the supplementary ingest above, or an ingest step in the collector workflow that runs before T−90. Without it, many predictions abstain.
2. **Production warehouse location.** The local `backend/data/warehouse.sqlite` is stale and has no player rows. The dry run used the read-only research copy `8d54345b`, and CI would need the same.
3. **ESPN source-use review.** This now also covers storing ESPN-derived injury statuses inside prediction records.
4. **Operations, carried over from 8D.3B:** the Actions budget, the research branch, and scheduler reliability.
5. **Runtime.** Inference needs `requirements-research.txt`: Python 3.12, LightGBM 4.7.0 and numpy 2.x (the dry run used 2.5.4). The tracked frozen model files and the 8D.0 `protocol.json` must be present. Loading the warehouse takes about 20 s per run, and schedules cost one GET per involved team.
6. **`code_commit`** must be a clean commit. It is recorded as `+uncommitted` here.

## 7. Requirements for moving to prospective collection
- [ ] The freshness ingest (copy-only) is built, tested, and on for every collector run.
- [ ] The snapshot v3 schema includes `season_type`.
- [ ] Inference is wired into the 8D.3B workflow after capture, as a separate step. It only adds `predictions/…`, and the 8D.3B append-only rule must be extended to include that path.
- [ ] A protocol for prospective evaluation is frozen before the first game (8D.2 PROSPECTIVE_PLAN), and code is committed so `code_commit` is clean.
- [ ] Source-use sign-off; the Actions or self-hosted runner decision; the research branch is created by the owner.

## 8. Tests and integrity
| Check | Result |
|---|---|
| New 8D.3C tests (in `test_player_pipeline_readiness.py`, run by the research CI job), 13 tests covering: roster candidates, hash and schema matching, a back-to-back stale game, a missing completed game, a game inside the lag, unavailable schedule or team map, target and future leakage, injury status not applied, missing-history abstention, post-tip refusal, snapshot tampering, reproducibility and immutability, minutes labelled a median | pass |
| Research suite (LightGBM required) | **131 passed** |
| Full backend suite | **1,294 passed** (the 1 existing warning) |
| Tracked research artifacts changed | 0; the 8C.3, 8D.1 and 8D.2 artifact hashes verify |
| 8D.1 verdict | INCONCLUSIVE (unchanged) |
| Warehouse copy SHA | `8d54345b…` (unchanged) |
| `git diff --check` | clean |
