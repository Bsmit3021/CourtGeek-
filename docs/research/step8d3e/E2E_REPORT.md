# Step 8D.3E: end-to-end prospective pipeline dry run and data-quality review (RESEARCH_ONLY)

**Verdict: the full chain works offline and reproducibly, with safe failure handling.** The chain is: pregame snapshot → verified base → missing-game audit → copy-only top-up → full integrity and freshness gates → frozen models → immutable record and operation ledger. One authentic pregame run produced complete predictions. Prospective collection still needs the operational items in section 6. Nothing is scheduled, pushed, published or corrected.

## 1. Quarantined game 401909943 (HOU at PHX, 2026-11-08 02:00Z, 99–102)
Full evidence (derived values and source SHA-256s only) is in `quarantine_401909943_evidence.json`.

| HOU (ESPN 10) | Value |
|---|---|
| Rebounds: sum of athlete lines (parser) | **45** |
| Rebounds: sum of athlete lines (independent raw-JSON sum) | **45** |
| Rebounds: ESPN team box, summary | **46** |
| Rebounds: ESPN team box, scoreboard | **46** |
| ESPN's own totals row in the box score | 46 (15 OREB) |
| Offensive rebounds: athletes vs team box | 14 vs **15** |
| Defensive rebounds: athletes vs team box | 31 vs 31 |
| Play-by-play HOU offensive-rebound plays | 22 (14 credited to athletes, 8 unattributed "team rebounds") |

- **Validator finding:** `team_rebounds_assists`, unexplained, `{reb: players 45, team 46}`. PHX reconciles.
- **Classification:** a provider inconsistency inside ESPN's published box. One team offensive rebound is counted in the team totals but belongs to no player line. It is not a CourtGeek parsing or ingestion error, not a scoreboard/summary mismatch, and not incomplete source data.
- **Resolution:** it can't be resolved in code without changing data. Using this game requires a separate, evidence-based `reconciliation_exceptions` entry, a human manifest review. **None was made.** Until then HOU abstains, and HOU's opponents abstain for PTS/REB/AST.

## 2. Orchestrator
**`backend/scripts/research_pregame_pipeline.py`** has two modes:
- `capture`: records the sources an existing snapshot needs, read-only;
- `run`: offline, with `--replay` for re-runs after the fact.

It reuses 8D.3A–D. Each step writes to an append-only ledger shard (`ledger/pipeline-<start>-<snapshot>.jsonl`):

`pipeline_started` → snapshot verify → tip-off gate → base exists and SHA matches → base full validation → frozen-model hash and schema check (`verified`) → schedules (failures are logged per source) → copy-only top-up (`topup_done`, with added and quarantined games) → final temp validation → **source-timestamp audit** → frozen inference → `predictions/…` (or `replays/predictions/…`) → `ops/<record>-<game>.json` → `pipeline_done`.

- **Authenticity:** `provenance.authentic_pregame` is true only if the snapshot, **every** source used and the inference itself are before tip-off.
  - In pregame mode, a run after tip-off is refused, and so is any source retrieved at or after tip-off.
  - In replay mode, the run is allowed, but the record lists the late sources, is labelled `offline_replay`, and is written under `replays/`. Nothing is backdated.
- **Per-player availability report** (in the ops record):
  - `availability`: complete (P(play) + minutes + PTS/REB/AST), partial or abstained;
  - which outputs were produced;
  - the own team's history status;
  - machine-readable reasons, flags, and the ESPN status, carried but not applied.
- **Verified at each run:**
  - the one-to-one ESPN-to-warehouse team map (`team_map_size` 30);
  - athlete IDs from the verified roster;
  - model hashes against the 8D protocol, and the feature schema;
  - base, temp and top-up record SHAs, held separately from the model training hashes.

**Code changes:**
- `pregame_inference.predict_game` gains an explicit `replay` flag and `provenance`.
- `DuplicateRecord` separates a real duplicate from other file errors.
- `warehouse_topup.required_games` turns an unavailable team schedule into a targeted abstention instead of a run failure.
- A replay can never produce a pregame label.

## 3. Runs (offline from fixed source fixtures; base `8d54345b…` unchanged throughout)
| Run | Game | Mode / sources | Result | Complete / partial / abstained | Authentic pregame |
|---|---|---|---|---|---|
| A | 401909953 CLE at CHA (tip-off 11-10 00:00Z) | snapshot 00:53:18Z, sources ≤ 00:53:24Z, inference 00:53Z | CLE 401909940 **added** (25 rows); both teams usable | **21 / 6 / 6** | **yes** |
| A, rerun into a fresh store | same | same fixtures | identical values hash `4885efc2…` and temp SHA `28209c23…` | 21 / 6 / 6 | yes |
| A, duplicate | same, same store | — | `duplicate_prediction_skipped` | — | — |
| A, replay | same | `--replay` | same values hash; written to `replays/` | 21 / 6 / 6 | **no** (replay) |
| B | 401909957 DEN at HOU | real fixtures | DEN 401909938 added (28 rows); **HOU 401909943 quarantined** | 0 / 7 / 27 | yes |
| C | 401909957 | **invalid**: DEN score +3 | both games quarantined (`team_points`, `team_rebounds_assists`); temp left equal to base | 0 / 0 / 34 | yes |
| D | 401909953 | **failed** summary request | `source unavailable`; CLE missing → targeted abstention | 0 / 16 / 17 | yes |
| E | — | base file absent | `warehouse_release_unavailable` | — | — |
| F | — | base SHA ≠ expected | `warehouse_sha_mismatch` | — | — |
| H | 401909947 UTA at MIN (tipped off 00:00Z) | pregame mode after tip-off | `post_tipoff_refused` | — | — |
| H, replay | same | sources retrieved 00:55Z, after tip-off | ok; 9 late sources listed | 29 / 3 / 2 | **no** |

**Abstention reasons, run A:**
- `conditional_ineligible:insufficient_history` ×7;
- `participation_ineligible:feature_history_gap` ×5, plus `conditional_ineligible:feature_history_gap` ×5, both from the manifest-listed unavailable games;
- `participation_ineligible:insufficient_history` ×1.

**Totals:**
- **Distinct games:** 4 (401909953, 401909957, 401909947, plus the quarantine study 401909943).
- **Player evaluations:** 236 (7 runs that produced a record).
- **Runtime:** 5–7 s per run, of which about 2 s is warehouse loading, 2–3 s the top-up with stage validation, and under 1 s inference. Capture takes 7–15 read-only GETs per game.

## 4. Failure handling
**Covered by deterministic tests, 12 new, in `TestEndToEndPipeline`:**
- the complete path with top-up, authentic and immutable, with the full ledger sequence;
- reproducible values across stores;
- duplicate prediction skipped;
- post-tip-off refused, and replay labelled;
- a source retrieved after tip-off never supports a pregame record;
- an unreconciled game gives targeted abstention;
- a failed source request, and an unavailable schedule, each abstain;
- missing or wrong warehouse release;
- **interrupted ingestion** never reaches inference, stages are cleaned up and the base is unchanged;
- **storage failure** is reported;
- incomplete roster and injury report are logged;
- the availability classification.

## 5. Verification
| Check | Result |
|---|---|
| Research suite (LightGBM required) | **157 passed** |
| Full backend suite | **1,320 passed** (the 1 existing warning) |
| Base warehouse `8d54345b…`; local `warehouse.sqlite` | unchanged; untouched |
| Tracked research artifacts; 8D.1 verdict | unchanged; INCONCLUSIVE |
| `git diff --check` | clean |

## 6. Operational prerequisites for prospective collection
1. **A manifest review process** for quarantined games, such as 401909943. This is human, evidence-based, and outside this pipeline.
2. **A verified, current base warehouse release that CI can fetch,** with its SHA published. The local copy is stale, and the research copy ends 2026-11-07.
3. **A frozen prospective evaluation protocol** (8D.2 plan) committed before the first game, and clean commits so `code_commit` has no `+uncommitted`.
4. **Activating the 8D.3B workflow**, extended with: capture → `research_pregame_pipeline run`, private fixture artifacts, and the research branch storing `predictions/`, `ops/` and `ledger/` (all append-only).
5. **ESPN source-use review**, covering cached raw summaries and schedules and the injury statuses in records. Plus the Actions budget or a self-hosted runner.

## 7. Git readiness audit (nothing committed; the owner runs Git)
**Already committed:** 8C.3 `cb2246b`, 8D.0 `2b94fb8` and 8D.1 `236589d`.

**Include:**
| Commit | Files |
|---|---|
| 1. `research(8D.2): development-only uncertainty and calibration study (RESEARCH_ONLY)` | `backend/services/research/player_uncertainty.py`, `backend/scripts/research_player_uncertainty.py`, `backend/data/research/player_uncertainty/step8d2-8d54345b/` (8 files, about 370 KB, derived development metrics only) |
| 2. `research(8D.3A/B): pregame snapshot collector, append-only storage and monitoring (RESEARCH_ONLY, inactive)` | `backend/services/research/pregame_snapshots.py`, `backend/services/research/pregame_collection_ops.py`, `backend/scripts/research_pregame_snapshot.py`, `backend/tests/test_pregame_snapshots.py`, `docs/research/step8d3a/READINESS.md`, `docs/research/step8d3b/` (the workflow is **inactive**, under `docs/`) |
| 3. `research(8D.3C-E): frozen pregame inference, copy-only warehouse top-up, end-to-end pipeline (RESEARCH_ONLY, dry run)` | `backend/services/research/pregame_inference.py`, `backend/services/research/warehouse_topup.py`, `backend/scripts/research_pregame_inference.py`, `backend/scripts/research_warehouse_topup.py`, `backend/scripts/research_pregame_pipeline.py`, `backend/tests/test_player_pipeline_readiness.py`, `docs/research/step8d3c/`, `docs/research/step8d3d/`, `docs/research/step8d3e/` |

**Why the test file is in commit 3:** `test_player_pipeline_readiness.py` holds the 8D.2 *and* 8D.3C–E tests and imports the commit-3 modules, so it can only land there for every commit to pass CI. Commit 2's tests are self-contained, with no LightGBM and no later modules.

**Exclude (keep untracked or delete locally):**
- `backend/data/research/pregame_snapshots/step8d3a-dryrun/`: a schema-v1 sample with **ESPN injury comments**. Its report is copied to `docs/research/step8d3a/`.
- `backend/data/research/player_baselines/step8b-8d54345b/predictions.csv.gz`: contains **8B test-split predictions** (spent test).
- `…/predictions_validation.csv.gz` (8C.1/2/3), `…/oof_minutes.csv.gz` and the 15 `…/model_l1_*` / `model_l2_no_*` variant files: generated outputs that the frozen pipeline doesn't need. The validation reproduction (`--validate`) reads the predictions files locally; commit them only if you want CI-reproducible validation.
- `backend/data/corrections/d2_20261106/payloads/` and `backend/data/courtgeek/player_props.json`: unrelated (licensing review / not ours).
- Everything in the session scratch folder: raw ESPN fixtures, temp and stage warehouses, dry-run snapshots, prediction and ops records, ledgers. None of it is under the repository.
- Stashes `stash@{0}` and `stash@{1}`: preserve them.

Commands (from `nba_predictor/`):
```bash
git add backend/services/research/player_uncertainty.py backend/scripts/research_player_uncertainty.py backend/data/research/player_uncertainty/step8d2-8d54345b
```
```bash
git commit -m "research(8D.2): development-only uncertainty and calibration study (RESEARCH_ONLY)"
```
```bash
git add backend/services/research/pregame_snapshots.py backend/services/research/pregame_collection_ops.py backend/scripts/research_pregame_snapshot.py backend/tests/test_pregame_snapshots.py docs/research/step8d3a/READINESS.md docs/research/step8d3b
```
```bash
git commit -m "research(8D.3A/B): pregame snapshot collector, append-only storage and monitoring (RESEARCH_ONLY, inactive)"
```
```bash
git add backend/services/research/pregame_inference.py backend/services/research/warehouse_topup.py backend/scripts/research_pregame_inference.py backend/scripts/research_warehouse_topup.py backend/scripts/research_pregame_pipeline.py backend/tests/test_player_pipeline_readiness.py docs/research/step8d3c docs/research/step8d3d docs/research/step8d3e
```
```bash
git commit -m "research(8D.3C-E): frozen pregame inference, copy-only warehouse top-up, end-to-end pipeline (RESEARCH_ONLY, dry run)"
```
After the commits, `git status --short` should still list only the excluded paths above.
