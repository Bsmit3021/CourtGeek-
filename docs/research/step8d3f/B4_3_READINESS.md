# Step 8D.3F-B4.3: immutable warehouse provenance in pregame predictions (RESEARCH_ONLY)

**Verdict: implemented and verified offline.** `pregame-prediction-5` records carry a sealed, checked chain:

```
immutable base release → publication evidence → verified cached SQLite → validated top-up → final SQLite → inference
```

No real release was read, downloaded or published. Every release in the tests is a **clearly labelled offline fixture** (`builder: offline_fixture`, `validation.fixture: offline_test_only`), served by a fake transport with publication metadata set by the test. No workflow, protocol, model, frozen warehouse or historical record was changed. Nothing is committed.

## 1. What changed
| File | Change |
|---|---|
| `services/research/warehouse_release.py` | **Publication evidence** (`publication_evidence`) comes from the release API metadata only:<br>• `available_at_utc` = latest of the release `published_at` and both assets' `updated_at`;<br>• `immutable` is recorded.<br>The resolver refuses all of these:<br>• missing or invalid evidence;<br>• a mutable release (`require_immutable=True` by default);<br>• "published before generated" (HALT);<br>• a release not available before both tip-off and now.<br>`generated_at_utc` alone is never treated as publication. The reference is now `research-warehouse-reference-2` (adds `publication`); `-1` still verifies |
| `services/research/pregame_inference.py` | Records `RECORD_SCHEMA = pregame-prediction-5`.<br>`predict_game(..., warehouse_release=block)` writes v5. Without a block it writes `pregame-prediction-4`, exactly the B1–B3 record, which is never prospective-eligible.<br>New `warehouse_provenance()` builds the sealed block (`pregame-warehouse-provenance-1`). `warehouse_release_errors()` verifies it before inference; any error raises `InferenceRefused`, **even in replay**.<br>`timing_violations` now requires `warehouse_release.generated_at_utc` and `available_at_utc` to be strictly before `record_created_at_utc`, which is strictly before tip-off.<br>`verify_record` refuses a v5 record whose block is missing or unsealed, and any v1–v4 record that carries a block |
| `scripts/research_pregame_pipeline.py` | New entry point `run_pipeline_release()` (prospective). It resolves the release, then runs the existing pipeline on the release's read-only cache file, with `expected_base_sha` = the manifest SHA.<br>`t90_pin()`:<br>• T−30 reuses the base tag of the game's verified v5 T−90 record;<br>• an unreadable, non-v5 or ambiguous T−90 record means HALT;<br>• no T−90 record means the newest release, recorded as `no_t90_record`.<br>`run_pipeline()` keeps its B1–B3 behaviour when `release` is not passed |

### v5 `warehouse_release` block
```json
{
  "schema_version": "pregame-warehouse-provenance-1",
  "base": {
    "research-warehouse-reference-2": "tag, role, manifest/sqlite/gzip SHA, generated_at, parent, latest completed game, quarantined/unreconciled lists",
    "publication": "published_at, asset updated_at, digests, immutable, available_at_utc",
    "reference_sha256": "..."
  },
  "window_pin": {"window": "...", "pinned_release_tag": "...", "reason": "..."},
  "topup": {
    "record_sha256": "...", "record_verifies": true,
    "base_sqlite_sha256": "...", "final_sqlite_sha256": "...",
    "feature_cutoff_utc": "...", "history_usable_until_utc": "...",
    "added_games": [], "quarantined": [], "unsettled_games": [],
    "plan_states": {}, "sources": {"<game>": {"<source>": {"sha256": "...", "retrieved_at": "..."}}}
  },
  "final_sqlite_sha256": "...",
  "provenance_sha256": "..."
}
```

## 2. Fail-closed rules enforced before inference (`warehouse_release_errors`)
| Rule | Code |
|---|---|
| Block, base reference or top-up record hash does not verify | `provenance_seal` / `base_reference_seal` / `topup_record_hash` |
| Base is not a dated prospective release, or is the frozen 8d54345b warehouse | `base_not_a_prospective_release` / `frozen_warehouse_used_as_base` |
| Publication evidence absent | `publication_evidence_missing` |
| Base release lists unreconciled games | `base_has_unreconciled_games` |
| Top-up base ≠ release SQLite; final SHA ≠ top-up output ≠ the SQLite actually loaded | `topup_base_is_not_the_release` / `final_warehouse_sha_chain` |
| Top-up cutoff or usable-until ≠ the record's (post-cutoff information) | `topup_cutoff_mismatch` |
| An added game is quarantined or unsettled, or was not planned as missing | `topup_added_unresolved_game` / `topup_added_unplanned_game` |
| An added game's required source lacks a payload SHA or `retrieved_at` | `topup_source_provenance_missing` |
| T−30 base differs from its pin | `window_pin_mismatch` |

Release-level failures are reported as `warehouse_release_refused` with the resolver's reason and HALT flag, and no record is written. There is never a fallback to `warehouse-latest`, a local file or an older release.

## 3. Tests (offline, deterministic)
- **`TestWarehouseReleaseProvenance` (10 tests, in `test_player_pipeline_readiness.py`).** Runs the real pipeline end to end on the synthetic top-up warehouse:
  1. The v5 chain: base, top-up, final and runtime SHAs; timing; read-only cache; base unchanged.
  2. Missing publication evidence; a mutable release.
  3. Generated early but published after inference: refused. Timing rule unit cases: available after creation, or missing.
  4. A corrupt newest release halts, and the valid older release is **not** used.
  5. Tampering with the record or the block; v5 without a block; v4 carrying a block.
  6. T−30 reuses the T−90 tag despite a newer release, and records its own top-up. With no T−90 record it takes the newest release.
  7. T−30 fails closed on a v4 T−90 record.
  8. Top-up rules: quarantined, missing source time, unplanned, cutoff mismatch, record hash, SHA chain, pin.
  9. Unreconciled, frozen or non-prospective base.
  10. The v4 path is unchanged, and v1–v4 still verify.
- **`test_warehouse_release.py`.** The fake transport now carries release API metadata; the existing 25 tests are kept.

The fixture base ends on 2026-01-12, so one test fixture raises the staleness limit to 72 h. The production default stays 36 h.

## 4. Verification (clean checkout: `git archive HEAD` + the 5 modified tracked files; no untracked data)
| Check | Result |
|---|---|
| Research CI command (5 files, LightGBM required) | **224 passed** |
| Full backend suite | **1,446 passed, 2 skipped** (D2 evidence payloads, untracked by design), 1 existing warning |
| Prospective protocol `--verify` | `verified: true`, `bb277d3b…` |
| `git diff --check` | clean |
| Frozen archive `warehouse-8d54345b.sqlite` | still `8d54345b9e6f…` |

## 5. Limitations
- **Publication evidence is platform metadata.** It is trusted as reported by the release API through the transport. A real transport must read it from the authenticated API, not from the manifest.
- **`immutable` is required by default.** Until the owner enables GitHub immutable releases, every real release would be refused, unless `require_immutable=False` is passed explicitly.
- **Prospective eligibility of v4 records.** Protocol-1's `record_schemas` still names `pregame-prediction-2` as required, and cannot change without a new protocol version. The rule "only v5 records with verified provenance are scored" must be applied by the outcome and scoring step.
- **Unreconciled games in the base release refuse the whole record.** This is conservative. Per-team abstention would need B5.
- **No real transport yet.** `run_pipeline_release` has no CLI.

## 6. Remaining deployment blockers
1. **Real transport:** a `gh` / API wrapper returning `published_at`, `immutable`, asset `updated_at` and `digest`, plus an Actions cache keyed by `sqlite_sha256`.
2. **Producer step** in `daily_forecast.yml`, and the first real dated release (owner approval).
3. **Frozen release upload** and an **off-machine backup** of `8d54345b` (still outstanding).
4. **Repository immutable-releases setting** (owner).
5. **Scoring rule** that admits only verified v5 records, and the outcome collector.
6. **B5** quarantine review, **B6** source-use authorization, **B7** Actions budget and scheduler.
