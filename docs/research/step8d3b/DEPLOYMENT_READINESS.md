# Step 8D.3B: automated pregame collection, deployment readiness (RESEARCH_ONLY, DRY RUN)

**Verdict: the code is ready, but deployment is NOT ready.** Collection, storage, monitoring and the workflow work in an offline rehearsal and a local end-to-end rehearsal. Activation is blocked by the source-use review, the Actions budget, and warehouse freshness for the T−90/T−30 features (section 6). Nothing is scheduled, no remote branch exists, and nothing is published.

## 1. Proposed changes (none active)

| Change | Where | State |
|---|---|---|
| Collector schema v2: run metadata, no ESPN free text, reserved `inference` slot, IDs of the form game/window/capture-time, per-run ledger shard, `run_started` heartbeat | `backend/services/research/pregame_snapshots.py` | in working tree |
| Append-only branch commit, monitor, cron model, simulator | `backend/services/research/pregame_collection_ops.py` | in working tree |
| CLI: `--monitor`, `--commit-branch`, `--no-push`, GitHub run metadata | `backend/scripts/research_pregame_snapshot.py` | in working tree |
| Workflow | `docs/research/step8d3b/research_pregame_collect.yml` | **inactive**: outside `.github/workflows`, cron commented out |
| Storage branch | `research/pregame-snapshots` (orphan) | **not created** |

**Workflow design:**
- **Triggers:** `workflow_dispatch` (dry run by default). A commented-out cron runs every 10 minutes at :03, :13 and so on, 15:00–04:59 UTC, October–June.
- **Concurrency:** group `research-pregame-collect`, with `cancel-in-progress: false`. This is separate from `ci-*`, `daily-forecast` and `weekly-benchmark`.
- **Job:** an 8-minute timeout and `contents: write`. It checks out main for the code and the research branch for the store.
- **Guard step:** the store's HEAD must be the research branch.
- **On failure:** the run's unpushed snapshots and ledger are uploaded as a private run artifact (7 days).
- **Isolation:** pushes to the research branch don't trigger CI (`push: [main]` only), and commits made with GITHUB_TOKEN start no workflows.

**Storage layout:**
```
research/pregame-snapshots
├── README
├── snapshots/<game_id>/<T-90|T-30|dry_run>/<YYYYMMDDTHHMMSSZ>.json   (0444; content SHA-256)
└── ledger/<github_run_id>-<attempt>.jsonl                             (one shard per run)
```
- **Commits only add files.** Any modification, deletion or rename is refused before commit (`StorageFailure`).
- **Concurrent writers never touch the same path.** A rejected push runs `pull --rebase` and retries, up to 3 times.
- **A second capture of a window is skipped if seen locally.** If two concurrent runs both capture a window, both files are kept. The earliest is used and the monitor reports `duplicate_windows`.
- **Provenance:** every snapshot and event records the run ID, attempt, workflow, event, collector version and the source payload SHA-256s.

## 2. Verification

| Check | Result |
|---|---|
| Offline tests (`test_pregame_snapshots.py`): timestamps, identity, missing injuries, roster uncertainty, duplicates, source failures, schedule changes, integrity, cron ticks, delayed and dropped runs, concurrent git writers, refused tampering and deletion, unreachable remote, monitor, postponed and unavailable games, run metadata, no free text | **32 passed** |
| Full backend suite | **1,281 passed** (the 1 existing warning) |
| Research suite (LightGBM required) | **118 passed** |
| YAML: proposed workflow parses, has no `schedule`, unique concurrency group; existing workflows untouched | ok (actionlint isn't installed) |
| Local end-to-end rehearsal: bare repo standing in for the research branch, live read-only ESPN, `GITHUB_RUN_ID=900001` | 1 dry-run snapshot of game 401909947 (UTA at MIN, 46.8 min before tip-off), 34 players, 5 injuries matched by verified ID, none unresolved; committed and pushed with 2 files added, 1 attempt |
| `git diff --check` | clean |

## 3. Schedule simulation (14 game days, 129 games, 258 windows)
The synthetic slates have 2–12 games a day, tipping off from 17:00Z matinees to 03:00Z West Coast games.

| Cadence and runner delay | Runs | On time | Late | Missed | Median lead T−90 / T−30 (min) |
|---|---|---|---|---|---|
| 5 min, no delay | 2,328 | 100% | 0 | 0 | 100.0 / 40.0 |
| 5 min, typical (2% dropped, mean delay 4 min) | 2,273 | 100% | 0 | 0 | 97.3 / 38.0 |
| 5 min, heavy (10% dropped, mean delay 12 min) | 2,086 | 98.4% | 4 | 0 | 97.0 / 37.3 |
| 10 min, no delay | 1,164 | 100% | 0 | 0 | 100.0 / 40.0 |
| 10 min, typical | 1,138 | 99.2% | 2 | 0 | 97.8 / 37.6 |
| 10 min, heavy | 1,043 | 91.5% | 22 | 0 | 94.2 / 34.2 |

- **No simulated window was missed, duplicated or failed integrity.**
- **Captures land near the early edge of the ±10-minute tolerance.** A window becomes due at target − 10 minutes, so the median lead is about T−100 and T−40. If tighter timing is wanted, the "due" point can move to target − 5 minutes before activation.

## 4. Monitoring (`--monitor`, written to the run's step summary)
- **Captures:** windows scheduled against completed, counts by status (`on_time`, `early`, `late`, `missed`, `integrity_failure`), and the on-time percentage.
- **Timing:** median lead before tip-off for each window.
- **Unavailable windows:** `unavailable_first_seen_after_window`. The collector was running (heartbeat) but ESPN's schedule didn't yet list the game. These are kept separate from `missed`, which means no run happened.
- **Schedule:** postponed or cancelled games (excluded from the denominator), games that vanished from the schedule, schedule changes.
- **Failures:** source failures by source, capture refusals.
- **Data quality:** duplicate windows, roster conflicts, unresolved injury identities by reason.
- **Integrity:** hash mismatches, or a capture time at or after tip-off.
- **Proposed alert thresholds:** on-time below 95% over 7 days, any integrity failure, or a source-failure rate above 5% of runs.

## 5. Readiness for frozen-model inference

| Requirement | Status |
|---|---|
| Full pregame candidate roster | ✅ ESPN team rosters (athlete IDs) |
| Verified athlete and team identity | ✅ roster IDs; injuries matched by ID from the player-card link |
| Source timestamps | ✅ per-source `retrieved_at` and payload SHA-256; ESPN's own injury `date` |
| Availability information | ✅ ESPN status (Out, Day-To-Day, ...); a missing report is `report_unavailable`, never "healthy" |
| Feature snapshot, prediction timestamp, model version hashes | ⛔ `inference: null` is reserved; to be filled by a later step that computes features from warehouse rows with `fetched_at < captured_at_utc` and records the 8C/8B model file SHA-256s |

**Inputs the models need, and whether they're available before tip-off:**
- **Available from the schedule:** `is_home`, `season_type` and `rest_days`.
- **From earlier box scores, and only as fresh as the warehouse:**
  - the L3/L5/L10 minutes, PTS, REB and AST means;
  - `appearances_l*`, `listed_last_10`, `dnp_last_10_team_games`, `team_changed_l10`, `games_with_team`;
  - the `opp_allowed_*_l10` opponent features;
  - the 8B frequency and logistic inputs.
- **The blocker is freshness:** the warehouse is refreshed once a day at 04:30 UTC (`daily_forecast.yml`). A West Coast game ending after 04:30 UTC is missing until the next day. So the next evening's T−90 features for a team on a back-to-back would silently drop the last game.
- **What fixes it:** an incremental box-score ingest before each capture day, or a per-player `history_complete_through` check that marks those rows `features_stale` instead of guessing. Nothing is computed from the target game or later games.
- **Not used by any model and not available:** starters, minutes restrictions, the official inactive list. Nothing was invented for them.

## 6. Outstanding blockers
1. **Source-use review (ESPN).** The rosters and injury report come from ESPN's undocumented public API, and its terms of use haven't been reviewed. What reduces the risk so far:
   - only derived fields are stored (IDs, names, status, ESPN date, payload hashes);
   - raw responses and ESPN's free-text injury comments aren't stored;
   - nothing is published, and the repository is private.

   Note: the 8D.3A sample in `backend/data/research/pregame_snapshots/step8d3a-dryrun/` is schema v1 and contains ESPN injury comments. **Don't commit it.**
2. **Actions budget (private repo).** The estimates below assume 1–2 billed minutes per run (each run is rounded up):

   | Cadence | Runs per day | Minutes per month |
   |---|---|---|
   | 10 min, 14 h/day | 84 | ~2,500–5,000 |
   | 5 min | 168 | ~5,000–10,000 |

   Free private-repo quotas are 2,000–3,000 minutes a month, so this is over quota and the overage would be paid. Options:
   - 15-minute cadence (not simulated; within the ±10 tolerance only when not delayed);
   - narrower hours on days with no matinees;
   - a self-hosted runner;
   - a gate step that exits within seconds (still billed 1 minute).
3. **Feature freshness** (section 5).
4. **Scheduler reliability.** GitHub cron can be delayed or dropped under load. The heavy-delay scenario gives 91.5% on time at 10 minutes, so use the 5-minute cadence or a self-hosted runner if the 95% target must hold.
5. **Clock.** `captured_at` is the runner's clock. GitHub-hosted runners are NTP-synced, but we don't record the HTTP `Date` header as a cross-check (optional).

## 7. Activation (owner only, after the blockers are cleared)
1. Create the branch:
   ```bash
   git switch --orphan research/pregame-snapshots && echo "RESEARCH_ONLY pregame snapshots" > README && git add README && git commit -m "init research snapshot branch" && git push -u origin research/pregame-snapshots && git switch main
   ```
2. Optional: add a branch-protection rule on `research/pregame-snapshots` that blocks force pushes and deletion.
3. Commit the collector code to main, then copy `docs/research/step8d3b/research_pregame_collect.yml` to `.github/workflows/research_pregame_collect.yml`, leaving `schedule` commented. Push.
4. Actions → *Research pregame collection* → Run workflow with dry_run = true. Check the step summary and the run artifact.
5. Run it with dry_run = false once, then uncomment `schedule` and push.
6. Review `--monitor` daily for the first week.

## 8. Rollback
- **Stop collection:** comment out `schedule` and push, or disable the workflow in Actions.
- **Keep the evidence:** the branch is append-only, so never delete or rewrite it. To retire it, keep it and remove the workflow.
- **Unaffected:** removing the workflow file doesn't touch the forecasts, warehouse, frontend or models.
