# Step 8D.3F: prospective evaluation protocol and deployment readiness (RESEARCH_ONLY)

**Verdict: the protocol is frozen and tested, but deployment is NOT ready.** The protocol is written, validated and hashed. Its rules are enforced in code by 61 synthetic tests. Seven blockers stand between this and the first scored game (section 9). Three of them need code changes to the prediction record, and four need owner decisions. Nothing was scheduled, published, retrained or committed.

| Item | Value |
|---|---|
| Protocol | `backend/data/research/prospective/protocol-1/protocol.json` (`prospective-protocol-1`) |
| Protocol SHA-256 | `bb277d3b6c9b3876116e16687499b7e9b3fd59bb988ba385caa8f3142431ad7e` (canonical JSON; `--verify` re-measures it from disk) |
| Code | `backend/services/research/prospective_protocol.py`, `backend/scripts/research_prospective_protocol.py` |
| Tests | `backend/tests/test_prospective_protocol.py` (61 tests, synthetic data only) |
| Protocol v2 / 8D.1 | Unchanged. The protocol v2 SHA-256 is pinned in the new protocol, and the 8D.1 verdict is still **INCONCLUSIVE** (both checked by a test). |

## 1. Audit of 8D.1–8D.3E
| Area | Finding | Consequence for the protocol |
|---|---|---|
| 8D.1 (protocol v2) | One-shot verdict INCONCLUSIVE; test split spent | A new protocol, a new version and only future games; v2 is referenced by hash only |
| 8D.2 prospective plan | It said "players absent from the box score score as DNP" | **Replaced.** Absence alone gives the `unknown` label, which isn't scored (section 4) |
| 8D.2 interval candidates | `lgbm_quantile_cqr_trainfold` needs quantile models that were never stored | Only `frozen_val_early_abs_conformal` is usable. Its symmetric offsets are copied into the protocol and the source `intervals.json` is hash-pinned |
| Frozen models | All 8 protocol v2 model files match on disk (the script refuses otherwise) | Pinned, along with the 4 feature schemas (8B, 8C.1, 8C.2, 8C.3) |
| 8D.3A/B collector | Snapshot schema v2, T−90/T−30 windows, ±10 min tolerance, append-only storage; the workflow is inactive under `docs/` | Reused as is |
| 8D.3C record (`pregame-prediction-1`) | Has `inferred_at_utc` but **no separate record-creation time**, and **no 8B baseline values** | Not eligible under this protocol (blockers B1 and B2) |
| 8D.3D top-up | Copy-only, stage-validated, quarantines on reconciliation failure | Quarantined teams abstain (fail-closed) |
| 8D.3E | HOU 401909943 quarantined; quarantine review is still manual | Blocker B5 |

## 2. What the protocol prespecifies
- **Eligible games:**
  - regular season, play-in or playoffs;
  - tip-off after the protocol is frozen;
  - not postponed, suspended or cancelled;
  - final after the settle delay.
- **Eligible candidates:**
  - `verified_pregame_roster` membership;
  - an authentic pregame record whose hashes verify;
  - every timing check passes;
  - an outcome label of `played` or `dnp`.

  Abstentions are counted for each reason and not scored.
- **Windows:**
  - T−90 is primary and the only one that enters the decision;
  - T−30 is analysed with identical rules and reported;
  - a missed window is never back-filled or replayed.
- **Sample size and stopping:**
  - minimum 42 days and 4,000 scored primary-window participation rows;
  - **one** analysis, on the first day both are met, judged on counts only;
  - hard stop at 84 days. If the target isn't met by then, the best possible verdict is INCONCLUSIVE.
- **Metrics:**
  - participation: log loss (primary), with Brier, ECE, AUC and a reliability table;
  - unconditional minutes, PTS, REB and AST: RMSE (primary), with MAE, bias and deciles;
  - conditional: minutes MAE, and RMSE for PTS, REB and AST;
  - intervals: coverage at 50/80/90% (±0.03), plus width and interval score.
- **Comparison:** LightGBM minus 8B, using a game-clustered paired bootstrap (2,000 reps, seed 8036, 95% percentile interval).
- **Paired comparisons:** for each endpoint, both pipelines must have values for exactly the same (game, athlete, window) keys. Otherwise `PopulationMismatch` is raised, the endpoint isn't scored and the paired-population gate fails.
- **Subgroups:**
  - home/away;
  - back-to-back;
  - low vs rotation minutes;
  - DNP in last 10;
  - team change;
  - ESPN injury status;
  - season type;
  - window.

  Only subgroups with n ≥ 200 count.
- **Decision:**
  - NO_GO is evaluated first: any gate fails, any primary endpoint is worse, or log loss is not better.
  - GO needs all of these:
    - every gate passes and the sample target is met;
    - log loss is better;
    - at least 3 of the 4 RMSE endpoints are better;
    - ECE ≤ 0.03;
    - decile gap ≤ 10% of the mean;
    - no reliable subgroup more than 5% worse;
    - 80% coverage within ±0.03.
  - Anything else is INCONCLUSIVE.
- **Gates:**
  - the protocol hash is recorded before the first scored game;
  - the frozen hashes are present in every record;
  - capture rate ≥ 95% in the primary window;
  - no timing violations;
  - paired populations are identical.

## 3. Timing rule (enforced by `timing_violations`)
Each of these must be strictly earlier than `record_created_at_utc`, which must itself be strictly earlier than the actual tip-off:
- the inference time;
- `history_usable_until`;
- the warehouse's latest `fetched_at`;
- the snapshot capture time;
- every snapshot source's `retrieved_at`;
- every top-up source's `retrieved_at`.

**Actual tip-off** is the earlier of the scheduled time and the first play-by-play wall clock.

Any missing timestamp **fails closed**. So current `pregame-prediction-1` records fail with `record_created_at_missing`.

## 4. Outcome collection
- **Finalization:** labels are finalized only at or after game end + 24 h, from a fresh read-only retrieval. `outcome_record` refuses an earlier finalization.
- **Labels:**

  | Label | Rule |
  |---|---|
  | `played` | A box-score row with a positive minutes value or a verified zero |
  | `dnp` | Only a box-score row flagged did-not-play, or the **official** inactive list |
  | `unknown` | Absent from the box score with no authoritative evidence, or the team box score is incomplete. Reported, not scored |
  | `pending` | Not final, or inside the 24 h delay |
  | `excluded_postponed` | Postponed, cancelled or suspended |

- **Separation from predictions:** outcome files (`prospective-outcome-1`) have their own SHA-256 and reference the prediction-record SHA-256s. They are refused if they carry any prediction field. Prediction records are never edited.
- **Corrections:** a new outcome file is written, and every difference is reported.

## 5. Warehouse source for prospective jobs (audit)
- **Today:** `daily_forecast.yml` restores the `warehouse-latest` release asset (`warehouse.sqlite.gz`, 16.4 MB; last uploaded 2026-11-08 16:18Z with GitHub digest `sha256:8e4af7b6…`), updates it, then **re-uploads it with `--clobber`**. The asset is mutable and replaced daily.
- **Specified procedure for prospective jobs (read-only):**
  1. `gh release download warehouse-latest --pattern warehouse.sqlite.gz` into the runner's temp directory. **Never upload.**
  2. Check the downloaded file's SHA-256 against the asset's API `digest`. If they differ, a download raced the daily re-upload: retry once, then abort.
  3. Gunzip it, record the SQLite SHA-256 in the record's `runtime.warehouse_sha256`, open it immutable, and run the full validator and coverage manifest. If any check fails, abort.
  4. Run the 8D.3D copy-only top-up on a temp copy, and record the base, temp and top-up-record SHAs.
- **Production data is never written:** no release upload and no manifest edits.
- **Unresolved (B4):** the race with the 04:30 ET re-upload, and there's no immutable dated asset to pin. The owner should decide whether the daily job also publishes a dated, never-clobbered asset.

## 6. ESPN, Actions, storage and scheduler audit (decisions not taken)
| Topic | Status |
|---|---|
| ESPN source use | **Unreviewed.** Undocumented public API. Only derived fields are stored; raw summaries are needed for outcomes and the top-up, and are kept as private run artifacts only. The 8D.3A v1 sample still contains injury comments: don't commit it |
| Actions budget | 10-minute cadence ≈ 2,500–5,000 min/month, against a 2,000–3,000 free quota. Outcome job +1 run/day (~30–60 min/month). **Owner decision** |
| Storage | About 13 KB per snapshot and 20 KB per record. Over 84 days at about 7 games/day × 2 windows, that's about 40 MB of records plus about 5 MB of outcomes. The private top-up fixture cache is larger and must stay out of Git |
| Scheduler | In the heavy-delay simulation, GitHub cron met only 91.5% on-time at 10 min, below the 95% capture gate. Needs a 5-minute cadence or a self-hosted runner. **Owner decision** |
| Clock | Runner NTP. An optional HTTP `Date` cross-check isn't implemented |

## 7. Monitoring and fail-closed behaviour
`monitor()` raises an alert for:
- capture rate below 95%;
- incomplete rosters;
- stale-history teams;
- quarantined games;
- source failures.

A timing violation or hash mismatch also raises **HALT**. Protocol behaviour for each case:

| Case | Behaviour |
|---|---|
| Incomplete roster | No record for that team |
| Stale history | Abstain |
| Quarantine | The team, and its opponents' PTS/REB/AST, abstain |
| Missed window | Counted, never back-filled |
| Source failure | Nothing written; logged |
| Hash mismatch | Abort before inference |

## 8. Verification
| Check | Result |
|---|---|
| `test_prospective_protocol.py` | **61 passed** |
| Research CI job (4 files, LightGBM required) | **164 passed** |
| Full backend suite | **1,388 passed** (1 existing warning) |
| `--verify` on the stored protocol | `verified: true` |
| All test inputs Git-tracked | yes (8D.0 protocol, 8B/8C model files and schemas, 8D.2 `intervals.json`, 8D.1 `decision.json`) |
| Historical artifacts, workflows, warehouse, frontend | unchanged |

## 9. Blockers and activation checklist
| # | Blocker | Kind |
|---|---|---|
| B1 | **Record schema `pregame-prediction-2`:** add `record_created_at_utc` (stamped after inference, before writing), and copy every snapshot source's `retrieved_at` and the top-up sources into the record | code |
| B2 | **8B reference values in the same immutable record.** The 8B pipeline (logistic P(play), minutes_l5, pts_l10, reb/ast rate × minutes) must be computed pregame from the same feature snapshot. Without it, no paired comparison is possible | code |
| B3 | **Pregame intervals:** write the 50/80/90% bounds (conditional point + frozen offsets) into the record so coverage is scored from pregame values | code |
| B4 | **Warehouse pinning:** handle the race with the daily clobbering re-upload; consider a dated immutable asset | owner decision + code |
| B5 | **Quarantine-review workflow** (human-reviewed coverage manifest entries) | process |
| B6 | **ESPN source-use review,** including private raw-summary storage for outcomes | owner decision |
| B7 | **Actions budget and scheduler reliability** (5-minute cadence or a self-hosted runner, to meet the 95% capture gate); the research branch is still not created | owner decision |

Also needed: an outcome collector script (finalize at +24 h, write `prospective-outcome-1`). The label rules and record builder exist; the ESPN retrieval wiring doesn't.

**Activation order (owner only, after B1–B7):**
1. Commit the protocol, and record the commit SHA and UTC time as the freeze time. Only games tipping off after it are eligible.
2. Implement B1–B3 under a new inference version and confirm `--verify` still passes. Any model, schema or offset change means a new protocol version.
3. Create the research branch and activate the workflow with a dry run first (the 8D.3B checklist).
4. Run `monitor` daily. A HALT stops the run.
5. Stop on `analysis_due`, run the single analysis, and report every metric.
