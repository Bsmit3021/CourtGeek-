# Step 8D.3F-B4.2: offline warehouse release infrastructure (RESEARCH_ONLY)

**Verdict: the offline infrastructure is implemented and tested.** B4 is **not** complete. Nothing has been published, there is no real transport or producer step, and records don't carry the reference yet (section 5). No upload, workflow, production data, protocol, model or record schema was changed. Nothing is committed.

## 1. What was built
`backend/services/research/warehouse_release.py`. It has no network code: all I/O goes through an injected `Transport`.

| Part | Behaviour |
|---|---|
| Manifest `research-warehouse-manifest-1` | Records:<br>• `release_tag`, `role`, `sqlite_sha256`, `gzip_sha256` and both sizes<br>• `generated_at_utc`, `parent_release`, `source` (run id, commit, builder, production digest)<br>• `coverage`: games, latest completed game, latest fetches, player rows and seasons, **measured from the file**<br>• `validation`: must be `pass`; lists quarantined and unreconciled games<br>• `manifest_sha256`: canonical JSON |
| `package()` | Writes `warehouse.sqlite.gz` (deterministic, mtime 0) and `manifest.json` into a **new** directory. It refuses an existing directory and a failed validation. It does not upload |
| Tags | Prospective: `research-warehouse-YYYYMMDDTHHMMZ-<sha12>`; the tag must name the generation time and the SQLite SHA. Frozen: `research-warehouse-frozen-8d54345b` only. `warehouse-latest` matches neither, so it is never a source |
| Frozen separation | The `frozen_modeling` role requires SHA `8d54345b9e6f…` and the frozen tag. A `prospective_base` carrying that SHA is refused. The prospective resolver never selects or pins the frozen tag |
| `Resolver.resolve_prospective(tipoff, pinned_tag=None)` | Picks the **newest** dated release generated before tip-off. A bad newest release is refused, with **no fallback** to an older one. `pinned_tag` lets T−30 reuse the T−90 release |
| Verification | **Asset level:** the asset API digest, manifest hash and identity are checked, then the gzip SHA and size, the gunzipped SQLite SHA and size.<br>**File level:** `PRAGMA integrity_check`, the file's coverage must equal the manifest's, and the optional local validator must return `pass`. The SHA is re-checked after all checks.<br>**Freshness:** the release must be generated before both tip-off and the current time, and must be no more than 36 h stale |
| Cache | Content-addressed at `<cache>/<sqlite_sha256>/warehouse.sqlite`. The file is written to a temp file and renamed atomically, then set read-only (0444) and opened `immutable=1`. A corrupt cache entry is discarded and downloaded again |
| Record support | `Resolved.reference(topup)` returns a hash-sealed `research-warehouse-reference-1` block: tag, role, manifest/SQLite/gzip SHAs, generation time, parent, latest game, quarantined and unreconciled games, top-up SHAs. `verify_reference(ref, path)` re-checks a file against it. **Not wired into `pregame_inference`:** the record schema stays `pregame-prediction-4`, and v1–v4 are untouched |

## 2. Fail-closed codes (`ReleaseRefused.reason`; `halt=True` marks possible tampering)
| Condition | Code | HALT |
|---|---|---|
| Release list unavailable | `release_list_unavailable` | no |
| No release generated before tip-off, or tag missing | `no_prospective_release_before_tipoff` / `release_missing` | no |
| Asset missing; download failed | `asset_missing` / `download_failed` | no |
| Stale (latest completed game > 36 h before tip-off) | `release_stale` | no |
| Manifest bytes, JSON, fields, hash or identity wrong | `manifest_digest_mismatch` / `manifest_unreadable` / `manifest_invalid` / `manifest_identity_mismatch` | yes |
| Asset digest, gzip or SQLite SHA mismatch; gzip corrupt | `asset_digest_mismatch` / `gzip_sha_mismatch` / `gzip_corrupt` / `sqlite_sha_mismatch` | yes |
| SQLite corrupt; coverage differs from the manifest | `sqlite_integrity_failed` / `coverage_mismatch` | yes |
| Local validator fails | `local_validation_failed` | yes |
| Generated after tip-off or after now | `release_generated_after_use` | yes |

Incomplete or unreconciled games are listed in the manifest and passed through the reference. Abstaining for them stays with the existing 8D.3D/E gates.

## 3. Tests: `backend/tests/test_warehouse_release.py` (25, offline)
They use synthetic SQLite files built per test and a fake transport, with no network and no real data. The frozen role is exercised by monkeypatching the expected SHA onto a synthetic file.

| Area | Tests |
|---|---|
| Manifest | fields and hashes, deterministic packaging, no overwrite, parent chain, tampering, failed validation |
| Frozen separation | exact SHA and tag; frozen never prospective; `warehouse-latest` and frozen ignored; real constants |
| Resolver | resolve + cache (read-only, no partial/WAL files), corrupt-cache redownload, newest-before-tip-off with no fallback, 8 parametrised fail-closed cases, corrupt SQLite under valid hashes, coverage mismatch, stale, generated-after-use, validator gate, T−30 pin |
| Records | deterministic reference, tamper detection, wrong file rejected, historical schemas unchanged |

## 4. Verification (clean checkout: `git archive HEAD` + the two new files; no untracked exports or data)
| Check | Result |
|---|---|
| Research CI command (4 files, LightGBM required) | **189 passed** |
| `test_warehouse_release.py` | **25 passed** |
| Full backend suite | **1,436 passed, 2 skipped** (D2 evidence payloads, untracked by design), 1 existing warning |
| Prospective protocol `--verify` | `verified: true`, `bb277d3b…` |
| `git diff --check`; tracked files modified | clean; none |
| Frozen archive `~/CourtGeek-archive/.../warehouse-8d54345b.sqlite` | still `8d54345b9e6f…` |
| `warehouse-latest` release | unchanged asset list; nothing uploaded |

The research CI job in `ci.yml` does not yet list `test_warehouse_release.py`. The full-suite job runs it. Adding it to the research job is a one-line change, left for the commit step.

## 5. Remaining blockers
1. **Real transport** (`gh release list/download` wrapper using the asset API `digest`), and caching in Actions keyed by `sqlite_sha256`.
2. **Producer step** in `daily_forecast.yml` (copy, validate, `package`, `gh release create` with no `--clobber`, `continue-on-error`). This needs owner approval: it changes a scheduled workflow and publishes data.
3. **Frozen release upload** of `8d54345b` (owner approval). The independent second backup is still deferred, so the local archive is the only durable copy.
4. **Immutable-releases repository setting**: owner, security setting.
5. **Record v5:** add `runtime.warehouse_release = Resolved.reference(...)` and make `timing_violations` require `generated_at_utc` before record creation, as a new schema version.
6. **Pipeline wiring:** `research_pregame_pipeline.py` should use `resolve_prospective` with `validate_warehouse_integrity` and the 8D.3D validator, instead of a local base path.
7. **B5** (quarantine review), **B6** (source-use authorization, including private retention of ESPN-derived releases) and **B7** (Actions budget and scheduler) are unchanged.
