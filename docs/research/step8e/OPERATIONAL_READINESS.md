# Step 8E: prospective collection operational readiness (RESEARCH_ONLY)

Audited 2026-11-12. Read-only: every GitHub call was a `GET`, no ESPN request was made, and no commit,
push, release, upload, workflow, repository setting, model or protocol was created or changed.

**Headline: the code is ready; the calendar is the binding constraint.** The 95% capture gate becomes
unsatisfiable inside the protocol's 84-day horizon if collection starts more than **4 days** after the
freeze. Today is day 2.

Tags: **[C]** confirmed in this audit · **[A]** assumption · **[U]** untested against the live source.

---

## 1. Current Git and artifact state

### 1.1 Frozen artifacts: unchanged **[C]**

| Check | Result |
|---|---|
| Protocol `--verify` | `verified: true`, `bb277d3b6c9b3876116e16687499b7e9b3fd59bb988ba385caa8f3142431ad7e` |
| Frozen model files | 8/8 match `protocol.json` |
| Feature schemas | 4/4 match |
| Interval source + offsets | match |
| Protocol v2 hash | matches |
| Tracked frozen model files | all 8 are tracked in Git, so CI gets them from `main` |
| Frozen warehouse | `8d54345b9e…` unchanged (section 3) |

No frozen artifact, protocol file or v5/outcome schema was modified by 8D.3B–8D.3E.

### 1.2 Tracked files modified (12)

Backend, all 8D.3B–8D.3E:
- `backend/services/research/pregame_inference.py` (+77) — `warehouse_release_errors`, `exception_scope`,
  `subgroup_labels` (`pregame-subgroup-labels-1`)
- `backend/services/research/warehouse_release.py` (+221) — `GitHubTransport`, `Publisher`,
  `release_changed_during_use`
- `backend/scripts/research_pregame_pipeline.py` (+95) — the `release_main` CLI subcommand
- `backend/tests/test_player_pipeline_readiness.py` (+568), `backend/tests/test_warehouse_release.py` (+152)

Frontend, from the parallel research-preview work — **not** part of 8D.3 and must stay separate:
- `next.config.js`, `src/lib/allPlayersToday.ts`, `src/components/today/AllPlayersToday.tsx`,
  `src/components/players/PropObservation.tsx` and their three test files

Total diff: 1,414 insertions, 38 deletions.

### 1.3 Untracked files

**8D.3B–8D.3E implementation — complete [C]**

| File | Lines | Role |
|---|---|---|
| `backend/scripts/research_prospective_score.py` | 1,380 | Stream B + Stream A, manifest, finalize, analyze |
| `backend/scripts/research_prospective_outcomes.py` | 341 | outcome collector, tip-off evidence |
| `backend/scripts/research_eligible_games.py` | 384 | hash-chained eligible-games ledger |
| `backend/scripts/research_prospective_cycle.py` | 341 | cycle orchestrator, append-only commit guard |
| `backend/scripts/research_warehouse_publish.py` | 95 | package + publish an immutable release |
| `backend/tests/test_prospective_score.py` | 2,084 | 104 tests |
| `backend/tests/test_eligible_games_ledger.py` | 558 | ledger |
| `backend/tests/test_prospective_outcomes.py` | 279 | outcomes |
| `backend/tests/test_warehouse_publish.py` | 218 | publisher (FakeGitHub) |
| `docs/research/step8d3b/PROSPECTIVE_WORKFLOW.md`, `research_prospective_cycle.yml` | — | runbook + inactive workflow |
| `docs/research/step8d3d/PRE_ACTIVATION_AUDIT.md`, `DUAL_STREAM_AUDIT.md` | — | earlier audits |

Full backend suite: **1,753 passed**, 1 pre-existing warning.

**Parallel research-preview work (preserve, commit separately)**
`backend/scripts/research_preview_export.py`, `backend/tests/test_research_preview_export.py`,
`src/lib/researchPreview.ts`, `src/components/research/`, `src/app/(app)/research-preview/`,
`src/__tests__/research/`, `src/__tests__/fixtures/research_preview_synthetic.json`,
`docs/research/step8d3f/MVP_PREDICTION_DELIVERY_AUDIT.md`.

**Research data and artifacts — do NOT commit**

| Path | Size | Why |
|---|---|---|
| `backend/data/research/player_stats_lgbm/step8c2-8d54345b/` (12 files) | 8.8 MB | ablation models + OOF/validation predictions, not protocol inputs |
| `backend/data/research/player_baselines/…/predictions.csv.gz` and two more `predictions_validation.csv.gz` | ~2 MB | derived evaluation output |
| `backend/data/courtgeek/player_props.json` | 348 KB | **paid-API output; never publish** |
| `backend/data/corrections/d2_20261106/payloads/` | 136 KB | raw provider payloads |
| `backend/data/research/pregame_snapshots/step8d3a-dryrun/` | 28 KB | dry-run scratch |

**`.gitignore` covers none of these.** It ignores `backend/data/*.sqlite*`, caches and env files only, so a
`git add -A` would commit all 8.8 MB plus the paid-API file. Every commit below uses explicit paths.

---

## 2. Recommended commit sequence

Six commits, each independently testable, no history rewriting. Nothing here is executed.

| # | Subject | Paths |
|---|---|---|
| 1 | `research: warehouse release reader, publisher and release CLI` | `backend/services/research/warehouse_release.py`, `backend/scripts/research_warehouse_publish.py`, `backend/scripts/research_pregame_pipeline.py`, `backend/tests/test_warehouse_release.py`, `backend/tests/test_warehouse_publish.py` |
| 2 | `research: v5 release provenance, exception scoping and subgroup labels` | `backend/services/research/pregame_inference.py`, `backend/tests/test_player_pipeline_readiness.py` |
| 3 | `research: eligible-games ledger and prospective outcome collector` | `backend/scripts/research_eligible_games.py`, `backend/scripts/research_prospective_outcomes.py`, `backend/tests/test_eligible_games_ledger.py`, `backend/tests/test_prospective_outcomes.py` |
| 4 | `research: dual-stream prospective scorer and sealed integrity manifest` | `backend/scripts/research_prospective_score.py`, `backend/tests/test_prospective_score.py` |
| 5 | `research: prospective cycle orchestrator and runbook` | `backend/scripts/research_prospective_cycle.py`, `docs/research/step8d3b/`, `docs/research/step8d3d/`, `docs/research/step8e/` |
| 6 | (separate, parallel work) `research preview: export and UI` | the research-preview paths in 1.3 |

Notes
- Commit 4 depends on 1–3 at import time; order matters.
- The frontend changes in 1.2 belong with commit 6, not with any 8D.3 commit.
- The workflow stays in `docs/`. Copying it to `.github/workflows/` is a separate, approved step with
  `schedule:` left commented out.
- Suggested pre-commit check per commit: `python -m pytest backend/tests -q` and
  `python -m backend.scripts.research_prospective_protocol --verify backend/data/research/prospective/protocol-1`.

---

## 3. Backup and integrity plan

### 3.1 The frozen warehouse, located and verified **[C]**

| Copy | Path | Size | SHA-256 |
|---|---|---|---|
| Archive (plain) | `~/CourtGeek-archive/research-warehouse/8d54345b/warehouse-8d54345b.sqlite` | 65,273,856 B | `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa` ✓ |
| Evidence (gzip) | `~/courtgeek-evidence/warehouse-snapshots/8d54345b/warehouse.sqlite.gz` | 16,283,796 B | decompresses to the same digest ✓ (gz itself `a550d5df…`) |

The archive copy is mode `0444` and ships `SHA256SUMS` + `README.md` with the verify procedure. The
production `backend/data/warehouse.sqlite` is a different, newer file (`945f2eaf…`) and is **not** the
frozen base — it is correctly `.gitignore`d.

Both copies are on this one Mac. A single disk failure loses the base every frozen model and the 8D.1
evaluation were built on.

### 3.2 Off-machine backup: destination options (no upload performed)

| Option | Pros | Cons |
|---|---|---|
| **Encrypted external disk**, stored off-site (recommended first step) | no third party, no egress, owner-controlled | manual, single location |
| GitHub immutable release `research-warehouse-frozen-8d54345b` | same trust root as the pipeline, digest-verified by the resolver, 16 MB gz is well inside limits | private-repo asset; needs the immutable-releases setting; owner decision on publishing research data |
| Cloud object storage with object-lock | versioned, cheap | third-party custody of private research data; credentials to manage |

Recommended: encrypted external disk **now**, plus the frozen GitHub release once approved, so the
pipeline's own resolver can verify the base it consumes.

### 3.3 Verification procedure (run on every copy, after every transfer)

```bash
cd <copy-dir> && shasum -a 256 -c SHA256SUMS
sqlite3 "file:$PWD/warehouse-8d54345b.sqlite?immutable=1" "PRAGMA integrity_check;"
```
Expect `warehouse-8d54345b.sqlite: OK` and `ok`. For the full validator, copy to a temp directory first and
run `python -m backend.scripts.validate_warehouse_integrity --read-only <copy> --player-checks` (24 checks).
Record date, digest and both results in the archive README. Never open the original writable.

### 3.4 Research storage audit

| Requirement | Status |
|---|---|
| Append-only records | `commit_research` in the cycle allows additions and appends only, under `snapshots/ ledger/ predictions/ outcomes/ ops/ status/ eligible/`. Prediction, outcome, analysis, manifest and pin files are written `O_EXCL` at mode `0444` |
| Independent integrity anchoring | three independent chains: the ledger's hash chain, per-record `record_sha256` / `outcome_sha256` seals, and the sealed integrity manifest with its `input_inventory` digest |
| Manifest + final-inventory preservation | one manifest per distinct input snapshot (`integrity-<inventory12>.json`), never overwritten; `manifest-index.jsonl` appends one line per cycle; `FINAL_INVENTORY.json` is write-once at `0444` |
| Growth control | manifests are deduplicated by input snapshot, so quiet cycles add one index line (~200 B) rather than a manifest. No pruning is implemented, by design |
| Backup and recovery | **gap**: no backup exists for the prospective store itself. It will live on the `research/prospective` branch, which GitHub cannot protect on this plan |
| Recovery procedure | ledger gaps self-heal through `backlog` (7 dates/cycle, oldest first); a missed prediction window is never back-filled, by protocol |

**Storage blocker:** branch protection and rulesets return HTTP 403 ("Upgrade to GitHub Pro"), so
append-only storage is enforced only by `commit_research` inside the workflow. A rewrite would be
*detectable* (ledger chain + record seals + manifest) but not *preventable*.

---

## 4. Deployment dependencies (immutable-release sequence)

Current state **[C]**: `immutable-releases` = `{"enabled": false, "enforced_by_owner": false}`; the only
release is `warehouse-latest` (mutable, `immutable: false`), which the resolver correctly refuses; only
branch `main` exists; the repo is private.

Ordered sequence, each step gated on the previous:

1. **Enable immutable releases** (repository setting; owner only — not touched here). Without it,
   `Publisher.immutability_enabled` refuses and every published release is mutable, so the resolver
   rejects it.
2. **Frozen release** `research-warehouse-frozen-8d54345b`: package and publish the verified base from
   §3.1, then verify the published asset's `digest: sha256:8d54345b9e…` through the resolver. This is the
   off-machine backup and the provenance root.
3. **Dated warehouse release** `research-warehouse-YYYYMMDDTHHMMZ-<sha12>`, produced by
   `research_warehouse_publish` with `--publish`: validation must pass first; open reconciliation
   exceptions and quarantined games are listed in the manifest, never hidden.
4. **Release provenance verification**: `Resolver` resolves the dated release, checks the manifest
   identity, asset digests, immutability and `release_changed_during_use`; `exception_scope` classifies
   the listed unreconciled games (all 22 currently classify as open-explained **[C]**).
5. **First inference using a verified release**: a manual `workflow_dispatch` dry run that pins that
   release, builds a T−90 snapshot and produces a v5 record whose `warehouse_release` block names the
   dated tag and its provenance digest.

Dependency chain: setting → frozen release → dated release → resolver verification → inference. Steps 2–5
each need owner approval; step 5 additionally needs ESPN source-use approval (B6).

---

## 5. Scheduling cost comparison

Measured from this repository's own recent runs **[C]** (`gh run list`, wall-clock per run):

| Workflow | Runs sampled | Mean | Min–Max |
|---|---|---|---|
| Slate Refresh (ESPN scoreboard, no inference) | 4 | 0.7 min | 0.5–1.2 |
| Daily Forecast (warehouse restore + inference) | 8 | 4.2 min | 0.2–5.2 |
| CI | 13 | 2.1 min | 1.5–2.8 |

A prospective cycle sits between the two: ledger scan + snapshot + top-up + inference + outcomes + status.
Estimate **2–4 min billed** per run **[A]**, since Actions bills whole minutes, rounded up per job.

Current scheduled load: Slate Refresh 3×/day + Daily Forecast 2×/day ≈ 13 min/day ≈ **400 min/month**,
plus CI on pushes. Free-plan allowance for a private repo: **2,000 min/month**.

| Option | Runs/day | Est. min/month | Fits 2,000? |
|---|---|---|---|
| (a) 5-min polling, 15:00–05:59 UTC (`2-59/5`) | 180 | 10,800–21,600 | **No — 5–10× over** |
| (b) Targeted pregame band, 10-min cadence | ~27 | 1,600–3,200 | **Marginal**, and it consumes the whole allowance |
| (c) Targeted band, 10-min cadence, one run covering all due windows | ~27 | 1,600–3,200 | same as (b); the win is correctness, not cost |
| (d) Self-hosted runner (this Mac or a small VPS) | any | 0 Actions minutes | **Yes** |
| (e) Paid minutes on the free plan ($0.008/min Linux) | 180 | ~$85–170/month | yes, at cost |
| (f) GitHub Team ($4/user/month, 3,000 min) | 180 | still over at 180 runs | only with (b)/(c) |

Sizing note: `WINDOW_TOLERANCE` is **±10 minutes**, so a 10-minute cadence is the coarsest schedule that
can still hit every T−90 and T−30 window. A 5-minute cadence buys one retry per window and nothing else.
The pregame band is roughly 17:20–22:10 ET (T−90 for the earliest tip through T−30 for the latest), about
4.5–5 hours, hence ~27–30 runs/day at 10 minutes.

**Recommendation:** (d) a self-hosted runner for collection, with GitHub-hosted Actions kept for CI. It is
the only option that satisfies a 180-run cadence at zero marginal cost, and it also removes the
cold-start `pip install` from every cycle. If a hosted runner is required, (b)+(f) is the cheapest
combination that fits, with the explicit cost that one missed window cannot be retried.

---

## 6. Frozen evaluation feasibility

The protocol is **not** modified or reinterpreted here. Its terms: freeze `2026-11-10T18:20:06Z`
(13:20 ET), eligible = NBA regular-season/play-in/playoff game with scheduled tip **after** the freeze,
capture ≥ 95% of eligible games at T−90, minimum 42 observation days, hard stop 84 days.

### 6.1 Already-missed windows are in the denominator **[C]**

`eligible_games` / `ledger_games` select games with `freeze < tip <= as_of`, and `date_range()` enumerates
every Eastern date **from the freeze date**, not from activation. So:
- every date since 2026-11-10 appears in `dates_without_settled_read` until the ledger reads it, and
  `analyze` is refused while the denominator is incomplete;
- `backlog` (7 dates/cycle, oldest first) will read those past dates and the ledger will discover their
  games as eligible with no T−90 record — correctly counted as missed, permanently lowering capture.

This is honest behaviour, and it makes delay expensive.

### 6.2 The arithmetic

Let `d` = days of eligible games missed before collection starts and `c` = days of collection with full
capture. Assuming a roughly uniform games-per-day (the rate cancels):

```
capture gate:  c / (c + d) >= 0.95   ->   c >= 19d
horizon:       d + c <= 84
minimum:       c >= 42
```

| d (days missed) | c required | total horizon | ≤ 84 days? | capture at c = 42 |
|---|---|---|---|---|
| 1 | 42 (minimum binds) | 43 | yes | 97.7% |
| **2 (today)** | 42 (minimum binds) | 44 | yes | **95.5%** |
| 3 | 57 | 60 | yes | 93.3% ✗ at the minimum |
| 4 | 76 | 80 | yes | 91.3% ✗ at the minimum |
| 5 | 95 | 100 | **no** | — |

**Two hard conclusions.**
1. **Collection must start within 4 days of the freeze** — by about 2026-11-14 — or the 95% gate cannot be
   met inside the 84-day hard stop, regardless of how well the pipeline performs afterwards.
2. **At d = 2 the 42-day minimum yields 95.5%, a margin of 0.5 points.** That is about 2 games out of a
   ~8-game night. Any later missed window pushes it under.

### 6.3 Risks

| Risk | Effect | Mitigation (no protocol change) |
|---|---|---|
| Each further day before activation | costs ~19 extra collection days | activate as early as the gates allow |
| Running only to the 42-day minimum at d = 2 | 0.5-point margin; one bad night fails the gate | plan the **full horizon**: at c = 82 the allowance rises to ~4.3 missed-day-equivalents, roughly 19 games of slack |
| A release outage or refusal | whole slate missed, never back-filled | pin a verified dated release before activation; alert on `warehouse_release_refused` |
| Cron skipped entirely (budget or runner) | missed windows; no alert until a later run | self-hosted runner + a `status/` age heartbeat (not implemented) |
| `plays[].wallclock` absent from real summaries **[U]** | every outcome refused → no scored rows | verify on the first real settled game before relying on it |
| No games on a date (All-Star break) | denominator unaffected; the ledger records an empty settled date | none needed; the 84-day horizon from 2026-11-10 ends ~2027-02-02, before the break |

---

## 7. Dependency-ordered activation checklist

### A. Offline, no approval needed (can proceed now)
- A1. Review the six-commit plan in §2 against the diffs.
- A2. Copy the frozen warehouse to an encrypted external disk and run §3.3 on the copy. Record the result.
- A3. Add `.gitignore` entries for the research data in §1.3 so no `add -A` can ever include them.
- A4. Decide the scheduling option in §5 (this decides A5 and C2).
- A5. If self-hosted: prepare the runner host offline (Python, dependencies, a checkout), registration later.
- A6. Re-run `pytest backend/tests -q` and the protocol `--verify` immediately before any commit.

### B. Owner approval required (no code dependency)
- B1. ESPN source use, including private raw-summary handling (blocks every live step).
- B2. Commit 8D.3B–8D.3E to `main` after review (§2).
- B3. Enable the repository immutable-releases setting.
- B4. Publish the frozen `research-warehouse-frozen-8d54345b` release (§4.2).
- B5. Create the `research/prospective` branch, accepting that GitHub cannot protect it on this plan.
- B6. Copy the workflow into `.github/workflows/` with `schedule:` commented out.
- B7. Confirm `PROTOCOL_FREEZE_UTC = 2026-11-10T18:20:06Z`.
- B8. Accept the Actions budget decision from A4 (paid plan, self-hosted runner, or narrowed schedule).
- B9. Accept the §6.2 feasibility position: activate within the 4-day limit and plan the full horizon.

### C. Requires live source verification (after A and B)
- C1. One manual `workflow_dispatch` dry run, `dry_run: true`, on a game day. Expect: ledger scans and
  backlog succeed, snapshots captured, inference **refused** with `warehouse_release_refused` (expected
  until a dated release exists), `status` capture 0, a sealed manifest written.
- C2. From that run's output confirm on real data: `season.type` values, status `state`/`completed`/name,
  scoreboard dates, and — the morning after — whether the summary carries `plays[].wallclock`.
- C3. Publish the first dated warehouse release and verify its provenance through the resolver (§4.3–4.4).
- C4. A second manual dry run before a T−90 window, now with the dated release pinned, to exercise the
  full inference path. Review the produced v5 record by hand.

### D. Must stay disabled until C passes
- D1. The `schedule:` block in the prospective workflow.
- D2. Non-dry-run cycles that write to `research/prospective`.
- D3. `finalize` — only after the 42-day minimum and a complete ledger.
- D4. `analyze` — the one permitted run; requires `analysis_due`, a complete ledger, no HALT and a pinned
  inventory.
- D5. Any production use of the models, which additionally requires verdict GO plus owner approval.

**Critical path to the first controlled real pregame inference:**
B1 → B2 → B5 → B6 → C1 → B3 → B4 → C3 → C4. Everything in A can run in parallel today, and §6.2 says the
path through C1 should complete within days, not weeks.
