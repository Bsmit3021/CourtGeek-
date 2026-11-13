# Step 8E.1: worktree isolation, data versioning and audit-ready deployment plan (RESEARCH_ONLY)

Planned 2026-11-13. **Nothing was executed**: no worktree was created, no file moved, no stage, commit,
push, reset or cleanup, no DVC install or remote, no upload, no release, no workflow activation, no
protocol or frozen artifact change. Every GitHub call was a `GET`; no ESPN request was made.

Legend: **[V]** verified in this audit · **[R]** recommendation · **[A]** needs owner approval ·
**[?]** assumption stated as such.

---

## 0. Verification summary **[V]**

| Check | Result |
|---|---|
| Protocol `--verify` | `verified: true` · `bb277d3b6c9b3876116e16687499b7e9b3fd59bb988ba385caa8f3142431ad7e` |
| Frozen model files / feature schemas | 8/8 · 4/4 match `protocol.json` |
| Interval source, offsets, protocol v2 hash | all match |
| Frozen warehouse archive | `shasum -c SHA256SUMS` → `warehouse-8d54345b.sqlite: OK` |
| Backend regressions | **1,753 passed**, 1 pre-existing warning |
| Frontend regressions | **775 passed**, 69 suites (jest) |
| Repo state | `main` at `876f31b`; a second worktree already exists at `…/nba_predictor-release` on `feat/today-player-odds` |
| Working tree | 12 tracked modifications, 50 untracked files (inventory in §1.1) |

---

## 1. Worktree layout and safe migration

### 1.1 File inventory, hashed **[V]**

Three disjoint groups. The hash column is `sha256[:12]`, recorded now so migration can be proved
byte-exact afterwards.

**Group A — `feature/prospective-pipeline` (19 files, 618 KiB)**

| St | sha256[:12] | Path |
|---|---|---|
| M | `7b02a8462a2d` | `backend/scripts/research_pregame_pipeline.py` |
| M | `0c3cd5c2ba7d` | `backend/services/research/pregame_inference.py` |
| M | `6386e5d36140` | `backend/services/research/warehouse_release.py` |
| M | `65b84d67dd46` | `backend/tests/test_player_pipeline_readiness.py` |
| M | `3166e474c468` | `backend/tests/test_warehouse_release.py` |
| ?? | `ab1bae9bc7c9` | `backend/scripts/research_eligible_games.py` |
| ?? | `7c82acad2af8` | `backend/scripts/research_prospective_cycle.py` |
| ?? | `cbb14f721cf3` | `backend/scripts/research_prospective_outcomes.py` |
| ?? | `b5de37c8bcf9` | `backend/scripts/research_prospective_score.py` |
| ?? | `6e4102063f99` | `backend/scripts/research_warehouse_publish.py` |
| ?? | `28b13559b7a9` | `backend/tests/test_eligible_games_ledger.py` |
| ?? | `c7ca32b25b13` | `backend/tests/test_prospective_outcomes.py` |
| ?? | `1dcd9b04b8b3` | `backend/tests/test_prospective_score.py` |
| ?? | `9309337d0eef` | `backend/tests/test_warehouse_publish.py` |
| ?? | `9feaa61caec2` | `docs/research/step8d3b/PROSPECTIVE_WORKFLOW.md` |
| ?? | `c512b7c7dfc8` | `docs/research/step8d3b/research_prospective_cycle.yml` |
| ?? | `5a9a09f775c9` | `docs/research/step8d3d/DUAL_STREAM_AUDIT.md` |
| ?? | `3f567f8a771a` | `docs/research/step8d3d/PRE_ACTIVATION_AUDIT.md` |
| ?? | `db807019fa4f` | `docs/research/step8e/OPERATIONAL_READINESS.md` |

**Group B — `feature/research-preview` (16 files, 115 KiB)**
`next.config.js`; `src/lib/allPlayersToday.ts`; `src/components/today/AllPlayersToday.tsx`;
`src/components/players/PropObservation.tsx`; `src/__tests__/components/allPlayersToday.test.tsx`;
`src/__tests__/components/propObservation.test.tsx`; `src/__tests__/lib/allPlayersToday.test.ts`;
`src/lib/researchPreview.ts`; `src/components/research/ResearchPreview.tsx`;
`src/app/(app)/research-preview/page.dev.tsx`; `src/__tests__/research/researchPreview.test.ts`;
`src/__tests__/research/researchPreviewView.test.tsx`;
`src/__tests__/fixtures/research_preview_synthetic.json`;
`backend/scripts/research_preview_export.py`; `backend/tests/test_research_preview_export.py`;
`docs/research/step8d3f/MVP_PREDICTION_DELIVERY_AUDIT.md`.

**Group C — never migrated, never staged (27 files, 10.9 MiB)**
`backend/data/courtgeek/player_props.json` (**paid-API output**);
`backend/data/corrections/d2_20261106/payloads/*.json.gz` (raw provider payloads);
`backend/data/research/player_stats_lgbm/step8c2-8d54345b/` (12 ablation models + OOF/validation, 8.8 MiB);
`…/player_baselines/step8b-8d54345b/predictions.csv.gz`; two more `predictions_validation.csv.gz`;
`backend/data/research/pregame_snapshots/step8d3a-dryrun/`.

Group C is DVC's scope (§2), not Git's.

### 1.2 Layout **[R]**

```
~/CourtGeek - NBA Research Assistant /
├── nba_predictor/                      main            (stays as-is; the source of truth during migration)
├── nba_predictor-release/              feat/today-player-odds   (already exists)
├── nba_predictor-prospective/          feature/prospective-pipeline   (new)
└── nba_predictor-preview/              feature/research-preview       (new)
```

Both new branches are cut from `main` at `876f31b`, so neither inherits the other's work. Each worktree
gets its own `.venv` and `node_modules`; nothing is shared but the object store.

**The thing that bites:** `git worktree add` creates a *clean* checkout of the branch. It does not move
uncommitted edits or untracked files. Migration is therefore an explicit, verified copy — never a `mv`,
never a `git stash` that could be popped into the wrong tree, and never a `clean` in the original.

### 1.3 Migration procedure — commands provided, **not executed** **[A]**

Run the phases in order and stop at any mismatch. Phase 0–2 touch nothing in the original tree.

**Phase 0 — record the inventory (safe, read-only)**
```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor"
mkdir -p /tmp/8e1 && git status --porcelain -uall > /tmp/8e1/status.before
git diff > /tmp/8e1/tracked.before.diff
git rev-parse HEAD > /tmp/8e1/head.before
```

```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor" && git status --porcelain -uall \
  | awk '{print $2}' | while read -r f; do [ -f "$f" ] && shasum -a 256 "$f"; done \
  | sort -k2 > /tmp/8e1/hashes.before
```

**Phase 1 — write the two explicit file lists** (Group A and Group B from §1.1; Group C is absent by
construction, so no data file can ride along)
```bash
cat > /tmp/8e1/group-a.txt <<'EOF'
backend/scripts/research_pregame_pipeline.py
backend/services/research/pregame_inference.py
backend/services/research/warehouse_release.py
backend/tests/test_player_pipeline_readiness.py
backend/tests/test_warehouse_release.py
backend/scripts/research_eligible_games.py
backend/scripts/research_prospective_cycle.py
backend/scripts/research_prospective_outcomes.py
backend/scripts/research_prospective_score.py
backend/scripts/research_warehouse_publish.py
backend/tests/test_eligible_games_ledger.py
backend/tests/test_prospective_outcomes.py
backend/tests/test_prospective_score.py
backend/tests/test_warehouse_publish.py
docs/research/step8d3b/PROSPECTIVE_WORKFLOW.md
docs/research/step8d3b/research_prospective_cycle.yml
docs/research/step8d3d/DUAL_STREAM_AUDIT.md
docs/research/step8d3d/PRE_ACTIVATION_AUDIT.md
docs/research/step8e/OPERATIONAL_READINESS.md
docs/research/step8e/STEP_8E1_OPERATIONAL_PLAN.md
EOF
```

```bash
cat > /tmp/8e1/group-b.txt <<'EOF'
next.config.js
src/lib/allPlayersToday.ts
src/components/today/AllPlayersToday.tsx
src/components/players/PropObservation.tsx
src/__tests__/components/allPlayersToday.test.tsx
src/__tests__/components/propObservation.test.tsx
src/__tests__/lib/allPlayersToday.test.ts
src/lib/researchPreview.ts
src/components/research/ResearchPreview.tsx
src/app/(app)/research-preview/page.dev.tsx
src/__tests__/research/researchPreview.test.ts
src/__tests__/research/researchPreviewView.test.tsx
src/__tests__/fixtures/research_preview_synthetic.json
backend/scripts/research_preview_export.py
backend/tests/test_research_preview_export.py
docs/research/step8d3f/MVP_PREDICTION_DELIVERY_AUDIT.md
EOF
```

**Phase 2 — create the worktrees** (needs approval; creates directories only)
```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor"
git worktree add -b feature/prospective-pipeline ../nba_predictor-prospective main
git worktree add -b feature/research-preview     ../nba_predictor-preview     main
```

**Phase 3 — copy, never move** (`rsync --files-from` preserves paths and creates parents; `--ignore-times`
forces a content copy)
```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor"
rsync -a --ignore-times --files-from=/tmp/8e1/group-a.txt ./ ../nba_predictor-prospective/
rsync -a --ignore-times --files-from=/tmp/8e1/group-b.txt ./ ../nba_predictor-preview/
```

**Phase 4 — verify byte-exact, and verify the original is untouched**
```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor-prospective" \
  && while read -r f; do shasum -a 256 "$f"; done < /tmp/8e1/group-a.txt | sort -k2 > /tmp/8e1/a.after
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor" \
  && while read -r f; do shasum -a 256 "$f"; done < /tmp/8e1/group-a.txt | sort -k2 > /tmp/8e1/a.before
diff /tmp/8e1/a.before /tmp/8e1/a.after && echo "GROUP A BYTE-EXACT"
```

```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor-preview" \
  && while read -r f; do shasum -a 256 "$f"; done < /tmp/8e1/group-b.txt | sort -k2 > /tmp/8e1/b.after
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor" \
  && while read -r f; do shasum -a 256 "$f"; done < /tmp/8e1/group-b.txt | sort -k2 > /tmp/8e1/b.before
diff /tmp/8e1/b.before /tmp/8e1/b.after && echo "GROUP B BYTE-EXACT"
```

```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor" \
  && git status --porcelain -uall | diff /tmp/8e1/status.before - && echo "ORIGINAL UNCHANGED"
```

**Phase 5 — confirm no data file crossed over, and that each tree sees only its own work**
```bash
for d in ../nba_predictor-prospective ../nba_predictor-preview; do
  echo "== $d"; (cd "$d" && git status --porcelain -uall | grep -E "backend/data/|player_props|payloads/" \
    && echo "DATA LEAK - STOP" || echo "no data files"); done
```

**Phase 6 — independent tests in each worktree**
```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor-prospective" \
  && python3 -m venv .venv && .venv/bin/pip install -q -r requirements-research.txt \
  && .venv/bin/python -m pytest backend/tests -q \
  && .venv/bin/python -m backend.scripts.research_prospective_protocol --verify backend/data/research/prospective/protocol-1
```

```bash
cd "$HOME/CourtGeek - NBA Research Assistant /nba_predictor-preview" && npm ci && npm test && npm run typecheck
```

Expected: 1,753 backend passed and the protocol verifying in the prospective tree; 775 frontend passed in
the preview tree.

**Phase 7 — only after both trees pass, and only on explicit instruction**: remove the migrated files from
the original tree. Until then the original keeps every change, so nothing can be lost.

Prohibited at every phase without separate approval: `git add`, `commit`, `push`, `reset`, `checkout --`,
`clean`, `stash drop`, `worktree remove`, and any deletion in the original tree.

---

## 2. DVC storage architecture

### 2.1 What exists, and what DVC should actually cover **[V]**

| Dataset | Size | Where it lives now | Git | Suitable for DVC? |
|---|---|---|---|---|
| Frozen warehouse `8d54345b9e…` | 65,273,856 B (16 MB gz) | `~/CourtGeek-archive/…` (mode `0444`, `SHA256SUMS`) + `~/courtgeek-evidence/…gz` | no (`.gitignore`s `*.sqlite`) | **no — see §2.2** |
| 8 frozen model artifacts | ~2.4 MB total tracked (81 files) | in the repo | **tracked** | **no — do not migrate** |
| Ablation models + validation predictions | 8.8 MB | untracked, Group C | no | **yes** |
| Baseline / minutes / participation prediction CSVs | ~2.4 MB | untracked, Group C | no | **yes** |
| Dry-run snapshots, correction payloads | 164 KB | untracked, Group C | no | yes (payloads: private) |
| Prospective store (future) | grows per cycle | `research/prospective` branch | branch | no — it is append-only Git by design |

DVC is **not installed** (`dvc not found`, no module) **[V]**, so nothing is in flight.

### 2.2 Honest evaluation **[R]**

DVC is a good fit for the research-artifact directories: it keeps a small `.dvc` pointer in Git next to the
code that produced the artifact, so a commit pins an exact data version, and `dvc pull` reconstructs a
historical state. That is precisely what the ablation models and validation predictions need.

Two reasons **not** to make it the primary tool for everything:

1. **DVC addresses content by MD5 by default.** The project's entire integrity story — protocol
   `frozen_inputs`, record seals, the manifest, `SHA256SUMS` — is SHA-256. Using DVC's digest as the
   authority would weaken that. **Design decision: DVC is transport and versioning only; SHA-256 stays the
   authority**, carried in `SHA256SUMS` files committed to Git beside each `.dvc` pointer and re-verified
   after every `pull` (§2.5).
2. **The frozen warehouse should not depend on a mutable remote.** Its correct homes are the immutable
   GitHub release (`research-warehouse-frozen-8d54345b`, §4 of the readiness report), which the pipeline's
   own resolver verifies by digest, plus an encrypted off-site copy. Adding it to DVC as well is
   duplication without a new guarantee. **[R]** keep it out of DVC.

**Do not migrate the eight tracked frozen models.** They are 2.4 MB, they are protocol inputs resolved by
path, CI needs them from `main`, and moving them behind `dvc pull` would add a network dependency to
inference for no benefit. Verified: all eight are tracked **[V]**.

### 2.3 Proposed configuration (not applied) **[A]**

```
# .dvc/config          (tracked in Git - no secrets)
['remote "research"']
    url = /dev/null     # placeholder; the real URL is set per-machine, below
[core]
    remote = research
    autostage = false
    analytics = false
```

```
# .dvc/config.local    (NEVER committed; add to .gitignore)
['remote "research"']
    url = <rclone-crypt-or-s3-url>
```

Tracked pointers, one per artifact group, each committed with a sibling `SHA256SUMS`:
```
backend/data/research/player_stats_lgbm/step8c2-8d54345b.dvc
backend/data/research/player_baselines/step8b-8d54345b.dvc
backend/data/research/player_minutes_lgbm/step8c1-8d54345b.dvc
backend/data/research/player_participation_lgbm/step8c3-8d54345b.dvc
backend/data/corrections/d2_20261106.dvc
```

`.gitignore` additions required *before* any `dvc add` (so a slip cannot stage the data):
```
/.dvc/config.local
/.dvc/cache/
/.dvc/tmp/
backend/data/courtgeek/player_props.json
backend/data/corrections/*/payloads/
backend/data/research/**/predictions*.csv.gz
backend/data/research/**/oof_*.csv.gz
backend/data/research/player_stats_lgbm/**/model_l1_*.txt
backend/data/research/player_stats_lgbm/**/model_l2_no_*.txt
backend/data/research/pregame_snapshots/step8d3a-dryrun/
```

### 2.4 Encrypted off-machine remote **[R] [A]**

| Option | Encryption | Versioning / retention | Verdict |
|---|---|---|---|
| **rclone `crypt` over Backblaze B2** | client-side, keys never leave the Mac | B2 object lock + lifecycle | **recommended**: cheapest (~$6/TB-month, so cents here) with true client-side encryption |
| S3 + SSE-KMS | server-side (provider holds keys) | versioning + Object Lock (compliance mode) | strong retention, weaker custody |
| Encrypted external disk only | FileVault/LUKS | manual | keep as the third copy, not the remote |

Credential handling: never in the repo. Store the rclone config outside the worktree
(`~/.config/rclone/rclone.conf`, mode `0600`), reference the remote only from `.dvc/config.local`, and keep
the B2 application key scoped to the one bucket. No credential ever enters an Actions secret, because
collection does not need research artifacts.

Retention protections: bucket versioning on, Object Lock (governance) with a 1-year minimum, lifecycle
rules that expire *noncurrent* versions only, and `dvc gc` **never** run against the remote.

### 2.5 Verified push / pull procedure (not executed) **[A]**

```bash
# push (first time, from the original tree; nothing is uploaded without this explicit step)
dvc add backend/data/research/player_stats_lgbm/step8c2-8d54345b
( cd backend/data/research/player_stats_lgbm && find step8c2-8d54345b -type f -print0 \
    | xargs -0 shasum -a 256 > step8c2-8d54345b.SHA256SUMS )
dvc push -r research --verbose
```

```bash
# restore on another machine, then PROVE it with SHA-256, not with DVC's own digest
dvc pull -r research backend/data/research/player_stats_lgbm/step8c2-8d54345b.dvc
( cd backend/data/research/player_stats_lgbm && shasum -a 256 -c step8c2-8d54345b.SHA256SUMS )
python -m backend.scripts.research_prospective_protocol --verify backend/data/research/prospective/protocol-1
```

A restore is accepted only if `shasum -c` reports `OK` for every file **and** the protocol still verifies.

### 2.6 Git ↔ protocol ↔ data mapping **[R]**

A tracked table, `docs/research/DATA_VERSIONS.md`, appended to and never rewritten:

| Row | Content |
|---|---|
| Git commit | the commit that introduced or last changed the artifact |
| Protocol | `prospective-protocol-1` · `bb277d3b…` (and `step8d0-8d54345b` for v2) |
| Frozen base | warehouse `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa` |
| Artifact group | path + `.dvc` file |
| SHA-256 source | the committed `*.SHA256SUMS` |
| DVC md5 | taken from the `.dvc` pointer (transport identity only) |
| Verified on | date, machine, result |

The `.dvc` pointers are themselves Git-tracked, so `git checkout <commit> && dvc pull` reproduces the exact
dataset state for any commit, and the committed `SHA256SUMS` proves it independently of DVC.

---

## 3. GitHub Actions execution comparison

### 3.1 Evidence **[V]**

Measured from this repository's own recent runs (wall clock, `gh run list`): Slate Refresh 0.7 min
(0.5–1.2, ESPN scoreboard, no inference); Daily Forecast 4.2 min (0.2–5.2, warehouse restore + inference);
CI 2.1 min. Actions bills whole minutes, rounded up per job. Free-plan allowance for this private repo:
2,000 min/month; current scheduled load ≈ 400 min/month plus CI.

**A verified defect in the draft workflow:** `docs/research/step8d3b/research_prospective_cycle.yml`
installs `code/requirements.txt` only, but the cycle performs LightGBM inference and
`research_pregame_pipeline.py:254` calls `pi.runtime_info()`, which does `import lightgbm`. The draft needs
`requirements-research.txt` (lightgbm 4.7.0 + narwhals 2.28.0). With `cache: 'pip'` warm, that is roughly
20–40 s of extra setup per run **[?]**; cold, about a minute. Unfixed, every real run fails at import.

### 3.2 The constraint that actually decides this

`WINDOW_TOLERANCE` is **±10 minutes** and the capture gate is 95%. GitHub's hosted scheduler is explicitly
best-effort: scheduled workflows can be delayed under load, and runs can be dropped entirely. A delay
larger than 10 minutes turns a scheduled run into a missed window that the protocol forbids back-filling.

This — not the fact that the code is currently uncommitted — is the reason hosted cron is the weak option.
Correcting my Step 8E note: committing the code to `main` fully satisfies the "scheduled workflows run from
the default branch" requirement, so the uncommitted state is a sequencing item, not an argument for
self-hosting.

### 3.3 Comparison

| Option | Runs/day | Billed min/month | Timing control | Retry within the window | Maintenance | Fits free plan |
|---|---|---|---|---|---|---|
| (a) Hosted, 5-min polling 15:00–06:00 UTC | 180 | 10,800–21,600 | best-effort | yes (2 per window) | none | **no**, 5–10× over |
| (b) Hosted, targeted band, 10-min cadence | ~27 | 1,600–3,200 | best-effort | **no** — one shot per window | none | marginal; consumes the whole allowance |
| (c) Hosted (b) + paid minutes | ~27–180 | $13–170/month | best-effort | depends | none | n/a |
| (d) Self-hosted runner on this Mac | any | 0 | exact (local cron) | yes | must stay awake and online; a home IP talks to ESPN | yes |
| (e) **Dedicated VPS, ~$5/month** | any | 0 | exact (systemd timer) | yes | one small host to patch | yes |

Also relevant: scheduled workflows are disabled after 60 days of repository inactivity, which is a real
risk for an 84-day collection run on a quiet repo.

### 3.4 Recommendation **[R]**

**(e) a ~$5/month VPS** running the cycle on a systemd timer, with GitHub Actions kept for CI and for
`workflow_dispatch` dry runs. Reasons, in order: exact timing inside a ±10-minute window; retries available
within the window; no dependence on hosted-scheduler load or the 60-day inactivity rule; zero Actions
minutes, so the free plan continues to cover CI; and it removes `pip install` from every cycle.

Second choice is (d), the Mac as a self-hosted runner, which costs nothing but requires the machine awake
nightly and exposes a home IP to ESPN. (b) is viable only if the owner accepts that a single scheduler
delay above 10 minutes permanently costs a window, which §6 of the readiness report shows the capture
budget cannot absorb.

Whichever is chosen, the cycle code, the ledger and the append-only guard are unchanged; only the trigger
moves.

---

## 4. Immutable prospective audit-trail contract

### 4.1 What already exists **[V]**

The protocol (`bb277d3b…`, freeze `2026-11-10T18:20:06Z`); the hash-chained eligible-games ledger; sealed
`pregame-prediction-5` records and `prospective-outcome-1` outcomes; per-snapshot
`integrity-<inventory12>.json` manifests with an append-only `manifest-index.jsonl`; the write-once
`FINAL_INVENTORY.json` pin. What is missing is a **human decision record**: who decided what, on which
evidence, and why.

### 4.2 Proposed record: `decision-record-1`, append-only **[R]**

One file per decision, written once at mode `0444` under `decisions/` in the prospective store, named
`decision-<utc>-<sha12>.json`, with a sibling `decisions/index.jsonl` appended per entry. Sealed with
`decision_sha256` over the canonical body, exactly as the manifest is.

| Field | Source |
|---|---|
| `schema_version`, `label` | `decision-record-1`, `RESEARCH_ONLY` |
| `decided_at_utc`, `decision_kind` | the writer; one of `activate`, `finalize`, `analyze`, `capture_disposition`, `halt_review`, `abandon` |
| `protocol.sha256`, `protocol.freeze_utc` | `bb277d3b…`, `2026-11-10T18:20:06Z` — copied, never recomputed |
| `windows.eligible_t90[]` | every eligible `game_id` with its scheduled tip, from the ledger export |
| `windows.captured_t90[]`, `windows.missed_t90[]` | from the manifest's `windows["T-90"].admissible_keys` / `capture.missed_windows` |
| `windows.missed_reason{game_id: reason}` | `pre_activation`, `release_refused`, `run_skipped`, `window_tolerance_exceeded`, … — never blank |
| `capture.measured_rate`, `capture.numerator`, `capture.denominator` | the manifest's `capture` block |
| `feasibility.days_observed`, `.min_days` (42), `.max_days` (84), `.sample_rows`, `.target_rows` (4000) | `operational()` |
| `feasibility.remaining_days`, `.required_capture_days` | `c ≥ 19d` and `d + c ≤ 84` from §6.2 of the readiness report, with the arithmetic shown |
| `decision`, `rationale` | free text, required, minimum one sentence |
| `owner_authorization` | `{authorized_by, authorized_at_utc, statement}` — required for `activate`, `finalize`, `analyze`, `abandon` |
| `evidence` | `{manifest_sha256, input_inventory_sha256, ledger_head_sha256, protocol_sha256, analysis_sha256?}` |
| `anchor` | the independent integrity anchor, §4.4 |
| `previous_decision_sha256` | the prior record's seal — a hash chain over decisions |

### 4.3 The capture disposition, if 95% becomes unattainable **[R]**

If measured capture cannot reach 0.95 within the remaining horizon, a `capture_disposition` record is
**required** before any `finalize`. It must state the measured rate, the full missed-window list with
reasons, the arithmetic showing the shortfall, and one of exactly three dispositions:

1. `continue_to_hard_stop` — collect to day 84 and accept that the capture gate will fail, so the protocol
   yields NO_GO on `capture_rate_at_least_0.95`. The gate is left to fail honestly.
2. `abandon_prospective_evaluation` — stop collecting; no verdict is produced; the models stay unpromoted.
3. `new_protocol_after_this_one_concludes` — a *successor* protocol may be frozen later, only after this
   one has produced its NO_GO or been abandoned on the record. It never replaces, amends or reinterprets
   protocol-1.

Explicitly forbidden, and worth writing down because each is tempting: resetting the freeze time,
re-deriving the eligible set from activation instead of the freeze, deleting or excluding missed games,
widening `WINDOW_TOLERANCE`, rewriting a sealed manifest, or editing the protocol. The scorer already
enforces most of this; the record makes the intent auditable.

### 4.4 Independent integrity anchor **[R]**

The decision chain must be verifiable without trusting the repository, since GitHub cannot protect the
branch on this plan. Ordered by cost:

1. **Signed Git tag** per decision (`git tag -s decision-<utc>`) — ties the seal to the owner's key.
2. **Immutable GitHub release** carrying `decisions/index.jsonl` and the manifest — immutable once the
   repository setting is enabled.
3. **Off-repo witness**: append `{decided_at_utc, decision_sha256}` to a file on the encrypted DVC remote
   (B2 with Object Lock), so the chain exists in storage nobody can rewrite.
4. Optional: publish the digest somewhere with an independent timestamp if stronger non-repudiation is
   ever needed.

**[R]** 1 + 3 at minimum; add 2 once immutable releases are enabled.

---

## 5. Commit preparation sequence

Seven groups, explicit paths only, in dependency order. **No command below is executed.**

| # | Worktree | Subject | Paths |
|---|---|---|---|
| 1 | prospective | `research: warehouse release reader, publisher and release CLI` | `backend/services/research/warehouse_release.py` `backend/scripts/research_warehouse_publish.py` `backend/scripts/research_pregame_pipeline.py` `backend/tests/test_warehouse_release.py` `backend/tests/test_warehouse_publish.py` |
| 2 | prospective | `research: v5 release provenance, exception scoping and subgroup labels` | `backend/services/research/pregame_inference.py` `backend/tests/test_player_pipeline_readiness.py` |
| 3 | prospective | `research: eligible-games ledger and prospective outcome collector` | `backend/scripts/research_eligible_games.py` `backend/scripts/research_prospective_outcomes.py` `backend/tests/test_eligible_games_ledger.py` `backend/tests/test_prospective_outcomes.py` |
| 4 | prospective | `research: dual-stream scorer and sealed integrity manifest` | `backend/scripts/research_prospective_score.py` `backend/tests/test_prospective_score.py` |
| 5 | prospective | `research: prospective cycle orchestrator, runbook and audits` | `backend/scripts/research_prospective_cycle.py` `docs/research/step8d3b/` `docs/research/step8d3d/` `docs/research/step8e/` |
| 6 | prospective | `chore: ignore private research data and DVC local state` | `.gitignore` (the §2.3 block) |
| 7 | preview | `research preview: export, library and UI` | the 16 Group B paths |

Commit 4 imports 1–3, so the order matters. **Commit 6 ideally goes first** in the prospective tree, so
every later commit is made with the guards already in place.

Accident-prevention, in force before any staging:
- `git add -A` / `git add .` / `git commit -a` are prohibited in both worktrees. Use
  `git add -- <explicit paths>` only.
- Pre-stage check, run in the worktree:
  ```bash
  git diff --cached --name-only | grep -E "backend/data/|player_props|payloads/|\.dvc/(cache|tmp|config\.local)|\.env" \
    && echo "STOP: private or generated content staged" || echo "staged set is clean"
  ```
- Verified **[V]**: today's `.gitignore` covers `backend/data/*.sqlite*`, caches and env files only — none
  of Group C — so commit 6 is a prerequisite, not a nicety.
- Each commit ends with `pytest backend/tests -q` plus the protocol `--verify` (prospective tree) or
  `npm test && npm run typecheck` (preview tree).
- Attribution per repo convention; the owner commits.

---

## 6. Risks, dependencies and approvals

| # | Item | Type | Note |
|---|---|---|---|
| R1 | **Calendar.** Capture needs `c ≥ 19d` with `d + c ≤ 84`; activation must begin within 4 days of the freeze. Today is day 3 (2026-11-13) | risk | at `d = 3`, 42 days gives 93.3% → ~57 collection days are required. Day 5 is infeasible |
| R2 | Draft workflow installs the wrong requirements file (§3.1) | risk, verified | one-line fix; must land before C1 |
| R3 | Hosted-cron delay > 10 min permanently costs a window | risk | the reason for §3.4 |
| R4 | Scheduled workflows disabled after 60 days of repo inactivity | risk | irrelevant under (d)/(e) |
| R5 | Frozen base exists only on this Mac (two copies, one disk) | risk | §2.4 + the frozen release |
| R6 | `research/prospective` cannot be branch-protected on this plan | risk | detectable, not preventable; §4.4 anchor |
| R7 | `plays[].wallclock` unverified against the live source | risk | blocks every outcome if absent |
| A1 | ESPN source use (B6) | approval | blocks every live step |
| A2 | Create the two worktrees and run the §1.3 migration | approval | nothing moves until then |
| A3 | Commit groups 1–7, and push | approval | owner commits |
| A4 | Install DVC, create the B2 bucket and remote, first `dvc push` | approval | no upload before this |
| A5 | Execution host decision: VPS, self-hosted Mac, or hosted + paid minutes | approval | decides §3 |
| A6 | Enable immutable releases; publish the frozen then dated release | approval | repo setting is owner-only |
| A7 | Create `research/prospective`; copy the workflow with `schedule:` commented out | approval | |
| A8 | Accept the §4.3 disposition contract before `finalize` | approval | |

---

## 7. Shortest safe path to the first genuine pregame inference

Offline and parallel today, no approval needed: record the §1.3 Phase 0 inventory; draft the §2.3
`.gitignore` block; fix R2 in the draft workflow; prepare the VPS or runner host; re-run both suites and
the protocol verify.

Then, in order:

1. **A2** → migrate into the two worktrees and prove both suites green (§1.3 Phases 2–6).
2. **A3** → commit group 6 first, then 1–5 in the prospective tree; push the branch; merge to `main` after
   review. (Scheduled workflows need the code on the default branch.)
3. **A7** → create `research/prospective`; copy the workflow to `.github/workflows/` with `schedule:` still
   commented out.
4. **A1 + A5** → ESPN approval and the host decision.
5. **C1** → one manual `workflow_dispatch` dry run, `dry_run: true`, on a game day. Expect ledger scan and
   backlog to succeed, snapshots captured, inference **refused** with `warehouse_release_refused`, capture
   0, and a sealed manifest written.
6. **C2** → from that run confirm on real data: `season.type`, status `state`/`completed`/name, scoreboard
   dates, and the next morning whether the summary carries `plays[].wallclock` (R7).
7. **A6** → enable immutable releases; publish `research-warehouse-frozen-8d54345b`; then the first dated
   release; verify both through the resolver.
8. **C4** → a second manual dry run before a T−90 window with the dated release pinned. This produces the
   **first genuine pregame v5 record**. Review it by hand before anything recurring is enabled.
9. Write the `activate` decision record (§4.2) naming the capture position from R1, then enable the trigger
   chosen in A5.

A4 (DVC) and the §4.4 anchor are independent of this path and can proceed whenever approved; neither
blocks the first inference.

**Nothing in this document has been executed.** Steps 1–9 each wait on the approval named beside them.
