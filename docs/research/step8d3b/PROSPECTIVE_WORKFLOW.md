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

1. **Dated immutable warehouse releases.** A producer step in `daily_forecast.yml` (not changed here), and the
   repository immutable-releases setting. Until both exist, every inference attempt is refused.
2. **ESPN source-use review (B6)** and the **Actions budget** for a 5-minute cadence (B7). At about 18 runs/hour for
   15 hours/day, expect roughly 270 short runs/day.
3. **Quarantine review process (B5).**
4. **Create `research/prospective`** as a private research branch (an orphan branch with an empty first commit).
5. **Confirm `PROTOCOL_FREEZE_UTC`.** Use the protocol-1 commit time `9ece4a0`.
6. **Off-machine backup** of the frozen `8d54345b` warehouse.

## 6. Manual activation (owner only, after section 5)

1. Copy `research_prospective_cycle.yml` to `.github/workflows/`, leaving `schedule` commented out.
2. Run it by hand with `dry_run: true` on a game day, several times across T−90 and T−30. Check that the cycle
   summary has no `halt`, that records verify, and that the status capture rate and missed windows match the slate.
3. Run it by hand with `dry_run: false` for one slate and inspect the research branch.
4. Uncomment `schedule`. From then on, check `status/` daily; a HALT stops the run until it is reviewed.
5. Run `analyze` once, by hand, when `analysis_due` is true. Report every metric.
