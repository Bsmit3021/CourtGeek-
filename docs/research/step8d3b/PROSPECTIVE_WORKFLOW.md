# Step 8D.3B task 5B: prospective collection workflow (RESEARCH_ONLY, INACTIVE)

**Status:** integrated and tested on synthetic data only. Nothing is scheduled, nothing is published, and the
production `daily_forecast.yml` is untouched. The workflow file is `research_prospective_cycle.yml` in this folder;
it lives under `docs/`, so GitHub never runs it.

## 1. Stages (one idempotent cycle: `backend/scripts/research_prospective_cycle.py run`)

| # | Stage | Code reused | Fail-closed behaviour |
|---|---|---|---|
| 1 | Eligible-games ledger: scan ESPN scoreboard for Eastern dates today−3 … today+1 | `research_eligible_games.scan` (5A) | An outage is a `scan_failed` line; the date stays unread, so the export stays incomplete |
| 2 | Pregame snapshots for due T−90/T−30 windows | `pregame_snapshots.collect` (8D.3A/B) | Window past tip-off → `window_missed`; a second capture of a window is refused |
| 3 | Inference per snapshot without a record, while still pregame | `t90_pin` → `Resolver.resolve_prospective` → `capture` on the release file → `run_pipeline_release` pinned to that tag (tasks 1–2) | No/mutable/corrupt release → refused (corrupt = HALT); tip-off passed → `prediction_missed` once; duplicate → no write |
| 4 | Outcomes for predicted games the ledger shows final, ≥ tip-off + 24 h | `research_prospective_outcomes.collect` (task 3) | Collector re-checks game end + 24 h; integrity failure = HALT |
| 5 | Operational status | `research_prospective_score status --ledger` (tasks 4–5A) | Counts, capture rate, missed windows, alerts. **No accuracy metric, no verdict** |

Every stage result goes to this run's own ledger shard (`ledger/cycle-<run>.jsonl`). A failing stage never stops the
later ones and is never reported as a capture. Exit code: **0** healthy, **3** degraded (evidence committed, run
warns), **5** HALT (run fails; stop and review).

The single analysis (`research_prospective_score analyze --ledger`) is **not** part of the workflow. The owner runs it
once, by hand, when `status` reports `analysis_due: true`.

## 2. Storage (private research branch `research/prospective`)

| Path | Content | Rule |
|---|---|---|
| `snapshots/<game>/<window>/` | pregame snapshots | O_EXCL, read-only |
| `predictions/<game>/<window>/` | `pregame-prediction-5` records | O_EXCL, read-only, one per snapshot |
| `outcomes/<game>/` | `prospective-outcome-1` files | O_EXCL, read-only; corrections are new files |
| `eligible/ledger.jsonl` | eligible-games ledger | append-only, hash-chained |
| `ledger/*.jsonl` | per-run event shards (collector, pipeline, cycle) | new file per run |
| `ops/`, `status/` | cycle summaries, pipeline ops records, operational status | O_EXCL |

`commit_research` stages only these directories and refuses any change that is not an addition, except a pure append
to `eligible/ledger.jsonl` (checked against `HEAD`). Overwrites, rewrites and deletions abort the commit, and the
run's evidence is uploaded as a 7-day private artifact.

Not committed: raw ESPN source fixtures, the release cache and top-up work copies. These stay in `$RUNNER_TEMP`; each
record carries their SHA-256 and retrieval times.

## 3. Permissions and secrets

- `GITHUB_TOKEN` only (`contents: write`), passed as `GH_TOKEN`. It is used to push to the research branch and to
  read releases with `gh api` GETs. No other secret is used. `ODDS_API_KEY` is not used.
- No release is created or uploaded by this workflow.

## 4. Scheduling assumptions

- A 5-minute cadence. The 8D.3F simulation showed 10 minutes misses the 95% capture gate under heavy GitHub delay.
- The ±10-minute window tolerance means a run delayed by more than about 10 minutes can miss a window. That miss is
  counted, never back-filled.
- The concurrency group serializes cycles. Duplicate or queued runs find existing snapshots and records and write
  nothing new.
- Each night's games are settled by the scans of the following days (dates today−3 … today+1).

## 5. Owner decisions required before activation

1. **Dated immutable warehouse releases.** Half of this is now settled, verified against the live
   release API on 2026-11-24. The repository's immutable-releases setting is in effect:
   `research-warehouse-frozen-8d54345b` reports `immutable: true` with a SHA-256 digest on both
   assets, and `Resolver.resolve_frozen()` runs clean against it end to end with
   `require_immutable=True` -- sealed publication evidence (`available_at_utc 2026-11-13T17:46:10Z`),
   `reference_sealed` and `verify_reference` both true. The older `warehouse-latest` release is
   `immutable: false`, because its asset is re-uploaded every day, and the resolver refuses it by
   design. What is still missing is only the **producer**: no release matching
   `research-warehouse-<YYYYMMDDTHHMMZ>-<sqlite12>` exists, so `resolve_prospective` refuses with
   `no_prospective_release_before_tipoff`. One owner-approved run of `research_warehouse_publish
   --publish` creates the first; after that a producer step in `daily_forecast.yml` keeps them coming.
2. **ESPN source-use review (B6)** and the **Actions budget** (B7). The cadence is no longer a
   5-minute grid: see section 5c. The repository is private, so every minute is billed, and GitHub
   rounds each job up to the whole minute. At 2 minutes a run the original 180/day cost about
   $88/month and $790 a season; the schedule-aware 60/day costs about $29/month and $263, for the
   same capture coverage. (An earlier draft of this section said 18 runs/hour and ~270 runs/day;
   that was arithmetic error, not a cadence change.)
3. **Quarantine review process (B5).**
4. **Create `research/prospective`** as a private research branch (an orphan branch with an empty first commit).
5. **Confirm `PROTOCOL_FREEZE_UTC`.** Use the protocol-1 commit time `9ece4a0`.
6. **Off-machine backup** of the frozen `8d54345b` warehouse. This is in better shape than it
   looked: the warehouse is an immutable release asset, and it was recovered from the release into
   an empty cache on 2026-11-24 -- download, gunzip, SHA-256, SQLite integrity and coverage all
   matching the manifest, in 4.4 seconds. The open question is narrower than "is there a backup":
   GitHub is the only copy, so the decision is whether one copy on one platform is enough.

### 5b. Additional items for threshold probabilities (WP-F.3B/F.3C)

These are on top of the six above, which the threshold cycle inherits in full.

7. **Quarantine scope.** WP-F.3B quarantines PTS **3.5 through 13.5** from public serving: the owner
   directed 6.5-10.5, and 3.5, 4.5, 5.5, 11.5, 12.5 and 13.5 also exceeded ECE 0.03 on the WP-F.3
   holdout. 17 of 28 PTS thresholds stay publicly eligible; all 28 keep being collected privately.
   Confirm or narrow. This is a judgement call, not a technical gap.
8. **Threshold window t0.** The threshold protocol has its own window, so `score` needs its own
   `--freeze-utc` (the commit time of `threshold-protocol-1`). It is not `PROTOCOL_FREEZE_UTC`.
9. **Commit the WP-F.3 evaluation modules.** `threshold_evaluation.py`, `research_threshold_evaluation.py`
   and `test_threshold_evaluation.py` are still untracked. A clean runner cannot verify the preserved
   WP-F.3 verdicts without them.

Technical, not owner decisions (done or doable without approval): the frozen protocol directory is
committed at `backend/data/research/prospective/threshold-protocol-1/`; the workflow passes
`--threshold-protocol-dir` and verifies the freeze before any inference; `requirements-research.txt`
is already installed by the job.

### 5c. Schedule-aware execution and store growth (WP-F.3D.1)

**Every scheduled game tips on the half hour.** All 942 games on the 2027 schedule start at exactly
:00 or :30 past the hour, so T-90 and T-30 land on :00 or :30 too, and one run at such a mark serves
every window due in that minute: the T-30 of a 00:30 game and the T-90 of a 01:30 game are the same
instant. Only 28 five-minute slots a day are ever due, not 180.

The cadence in the workflow is therefore `20,28,50,58` over hours 13-23 and 0-3 UTC -- two attempts
per target, 8 and 0 minutes ahead of it. The capture band is the target +/-10 minutes
(`pregame_snapshots.TOLERANCE`), and Actions cron fires late but never early, so the pair holds
**100% of windows for delays up to 20 minutes**. A single attempt at :58 holds 100% up to 12 minutes
and then loses every window at once, because every game shares the same offsets -- there is no
graceful degradation, which is why there are two. The old `15-23`/`0-5` grid also covered 99.8%
rather than 100%: it started too late for the T-90 of the earliest tip-offs.

| plan | runs/day | runs/season | min/month at 2 min | $/month | $/season |
|---|---|---|---|---|---|
| original `2-59/5` | 180 | 49,140 | 10,944 | ~$88 | ~$790 |
| **schedule-aware `20,28,50,58`** | **60** | **16,380** | **3,648** | **~$29** | **~$263** |
| single attempt `28,58` | 30 | 8,190 | 1,824 | ~$15 | ~$131 |

At $0.008/min, billed in full: the ~31 runs/day of existing scheduled workflows already use most of
the 2,000-minute allowance, so it is safer to treat none of it as free.

**Store growth is the remaining cost, and it is not the clone depth.** `fetch-depth` is now 20
rather than 0, which makes the clone constant-cost; the commit guard only compares each path against
HEAD, so it needs no history. The bytes are the problem: a threshold block is about 800 bytes a row
and a full game-window block runs to roughly 700 KB, so blocks alone reach about **1.8 GB over a
season**, before snapshots and v5 records. Git packs it well, but `actions/checkout` has to write the
whole working tree every run, so by spring each run pays for a multi-gigabyte checkout against a
12-minute timeout. Three ways out, none of them taken here because each is the owner's call:
archive settled months into immutable release assets and keep only the live tail on the branch (fast,
but deleting from an append-only branch is a governance change); raise the timeout and accept the
cost; or hoist the constant strings that every row repeats into the block header, which is the real
3-4x saving but changes the block digest and so needs a protocol re-freeze.

## 6. Manual activation (owner only, after section 5)

1. Copy `research_prospective_cycle.yml` to `.github/workflows/`, leaving `schedule` commented out.
   It already verifies `threshold-protocol-1` and passes `--threshold-protocol-dir`; unset
   `THRESHOLD_PROTOCOL_DIR` to run the cycle exactly as before, writing v5 records with no
   threshold block.
2. Run it by hand with `dry_run: true` on a game day, several times across T−90 and T−30. Check that the cycle
   summary has no `halt`, that records verify, and that the status capture rate and missed windows match the slate.
3. Run it by hand with `dry_run: false` for one slate and inspect the research branch.
4. Uncomment `schedule`. From then on, check `status/` daily; a HALT stops the run until it is reviewed.
5. Run `analyze` once, by hand, when `analysis_due` is true. Report every metric.
