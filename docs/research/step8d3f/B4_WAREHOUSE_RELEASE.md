# Step 8D.3F-B4: stable warehouse release (architecture recommendation, RESEARCH_ONLY)

Status: **design only, awaiting the owner's decision.** No workflow was changed, nothing was uploaded, and no data was modified.

## 1. Audit findings
| # | Finding | Consequence |
|---|---|---|
| A1 | `daily_forecast.yml` (04:30 ET, active) restores `warehouse-latest/warehouse.sqlite.gz`, updates it, runs `validate_warehouse_integrity`, then `gh release upload --clobber` | The only published warehouse is **mutable**. Its digest went from `8e4af7b6…` (8D.3F audit) to `241bea63…` (asset updated 2026-11-10 17:17Z). A record cannot pin it |
| A2 | The rollback asset `warehouse-prebackfill-20261105.rollback.sqlite.gz` sits in the same mutable release | Nothing in the repo is immutable today |
| A3 | **Updated after B4.1:** the frozen modeling warehouse `8d54345b…` has been preserved locally at `~/CourtGeek-archive/research-warehouse/8d54345b/` as a read-only file. Its full SHA-256 (`8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`) is verified and SQLite `integrity_check` returns `ok`. **This is a local archive only, on the same machine. An independent off-machine backup is still outstanding.** It is not in any release, and the local `backend/data/warehouse.sqlite` is a different file (`945f2eaf…`, dated Oct 28) | **Still a risk until an off-machine copy exists.** A single disk failure or loss of this machine would leave the 8B–8D.2 artifacts impossible to re-validate (`--validate`). The second backup, or the approved frozen release, remains required |
| A4 | The 8D.3D top-up copies the base to a temp file, stage-validates it, quarantines failed reconciliation, records the base, temp and top-up SHAs, and never writes the base | Reused as is |
| A5 | `validate_warehouse_integrity` plus the coverage manifest and correction specs are the existing gates. They are tracked | Reused by the producer and the consumer |
| A6 | The repo is **private**, and its code licence is MIT. Release assets need a token, and `GITHUB_TOKEN` works inside Actions | The data stays private; making releases public is a B6 question |
| A7 | Records already carry `runtime.warehouse_sha256`, `warehouse_latest_fetched_at` and the top-up `extra_source_times` (B1) | Only release identity fields need adding (section 5) |

## 2. Options
| | **A. Dated immutable GitHub Releases (same private repo)** | B. Private object storage (S3/R2 with Object Lock) | C. In-repo (Git LFS) or Actions artifacts |
|---|---|---|---|
| Reliability | Good; same platform as CI. GitHub's "immutable releases" setting also locks the assets and tag | Excellent; WORM retention | LFS: 1 GB free quota, about 1.4 GB/84 days. Artifacts: 90-day maximum retention, so they **expire mid-window** |
| Cost | No charge for release storage or bandwidth | About $0.02/GB-month, so cents | LFS data packs are paid; artifacts count against the Actions quota |
| Access | `gh release download` with `GITHUB_TOKEN`; already used | New secrets, IAM and an SDK | Native, but limited as above |
| Licensing/privacy | Private repo, as now | Private bucket | Same as the repo |
| Complexity | **Lowest**: about 40 lines of workflow and a manifest | New vendor account and key rotation | Not viable |

## 3. Recommendation: option A
Publish one **new, never-overwritten** release per day, tagged `research-warehouse-YYYYMMDD-<sha12>`. Each release has two assets: `warehouse.sqlite.gz` and `manifest.json`. Turn on repository immutable releases, or as a fallback rely on the tag rule plus the consumer's hash checks. `warehouse-latest` stays exactly as it is for production; the research path never reads it.

**Freeze first.** Publish the frozen modeling warehouse once as `research-warehouse-frozen-8d54345b`, with a manifest stating `role: frozen_modeling, never_superseded`. Do this after the owner approves and before the scratch copies are lost. The script must refuse to upload unless the SQLite SHA-256 equals `8d54345b9e6f…`.

## 4. Manifest `research-warehouse-manifest-1`
```json
{
  "schema_version": "research-warehouse-manifest-1",
  "label": "RESEARCH_ONLY",
  "release_tag": "research-warehouse-20261111-ab12cd34ef56",
  "role": "prospective_base | frozen_modeling",
  "sqlite_sha256": "...",
  "gzip_sha256": "...",
  "size_bytes": 0,
  "source": {
    "parent_release": "research-warehouse-20261110-...",
    "parent_sqlite_sha256": "...",
    "production_asset_digest": "sha256:... (warehouse-latest digest copied from)",
    "workflow_run_id": 0,
    "commit": "...",
    "builder": "build_warehouse --current-season"
  },
  "generated_at_utc": "...",
  "coverage": {
    "latest_completed_game_utc": "...",
    "latest_fetched_at": "...",
    "games": 0,
    "player_rows": 0,
    "seasons": []
  },
  "validation": {
    "validate_warehouse_integrity": "pass",
    "research_validator": "pass",
    "coverage_manifest_sha256": "...",
    "correction_specs_sha256": "...",
    "unreconciled_games": [],
    "quarantined_games": []
  },
  "manifest_sha256": "canonical JSON hash, excluding this field"
}
```

## 5. Producer: new completed games become a new release
A new step in `daily_forecast.yml`. It runs after `Integrity check` and **before** the clobbering republish, and is `continue-on-error` so production is unaffected.
1. Copy the just-built `backend/data/warehouse.sqlite` to `$RUNNER_TEMP` (read-only open, SHA-256).
2. Run `validate_warehouse_integrity` and the 8D.3D research validator on the copy. Unreconciled and quarantined games are **listed in the manifest**, not hidden. If any check fails, nothing is published.
3. Write the manifest and gzip the copy. Run `gh release create <new tag> warehouse.sqlite.gz manifest.json`. A tag that already exists makes the step fail, because nothing is ever overwritten.
4. Upload a GitHub Actions artifact with the manifest for the audit trail.

Same-day games completed after the release are still added by the existing 8D.3D **copy-only top-up** at prediction time, on a temp copy. They are never published back.

## 6. Consumer and fail-closed rules (prospective pipeline)
1. List releases matching `research-warehouse-2*`, pick the newest by `generated_at_utc`, and download both assets.
2. Verify all of the following:
   - the gzip SHA-256 equals both the GitHub API asset `digest` and `manifest.gzip_sha256`;
   - the gunzipped SQLite SHA-256 equals `manifest.sqlite_sha256`;
   - `manifest_sha256` recomputes;
   - the tag name contains `sqlite_sha256[:12]`.
3. Re-run the validators locally, open the database immutable (`?immutable=1`), then run the top-up on a temp copy.

| Condition | Behaviour |
|---|---|
| No release, download failure, or asset missing | **Abort, no record** (counted as a capture miss) |
| Any hash mismatch or a manifest that doesn't parse | **Abort + HALT alert** (possible tampering) |
| Validator fails locally | Abort + HALT |
| Stale release (`latest_completed_game_utc` older than 36 h before tip-off) | Top-up must cover every required game. Otherwise the existing freshness gate makes the affected teams abstain |
| Unreconciled or quarantined game listed | That team, and its opponents' PTS/REB/AST, abstain (as in 8D.3D/E) |
| Top-up reconciliation failure | Quarantine and abstain (unchanged) |

The consumer never falls back to `warehouse-latest`.

## 7. Record reference
New records get a `runtime.warehouse_release` object (a new schema version, `pregame-prediction-5`; v1–v4 remain readable):

```text
{tag, manifest_sha256, sqlite_sha256, gzip_sha256, latest_completed_game_utc,
 topup: {base_sha256, temp_sha256, topup_record_sha256}}
```

`timing_violations` also requires `manifest.generated_at_utc` to be before record creation. Any scored record can then be reproduced by downloading that exact tag.

## 8. T−90 / T−30 compatibility
- The release is generated at about 04:30–05:00 ET, hours before the earliest tip-offs (about 12:00 ET on weekends). Both windows see the same day's release.
- A game the night before always finishes more than 4 h before the next day's T−90 cutoff, so the release covers it.
- An afternoon game before a same-night game (rare) is handled by the top-up.
- **Download cost:** a 16.5 MB download per run is too much at a 10-minute cadence. Cache the asset in `actions/cache`, keyed by `sqlite_sha256`, and re-verify hashes after every cache restore.
- **Release race:** both windows of one game should use the same release. Pin the tag chosen at T−90 for that game's T−30 run, unless the T−90 run had no record.

## 9. Dependencies
- **B5 (quarantine review):** the manifest lists quarantined and unreconciled games, but clearing a game needs the human review workflow. Until then those teams abstain, which lowers the capture rate.
- **B6 (source-use):** releases store ESPN-derived data. Production already does this privately, but a research archive kept for 84+ days needs the owner's source-use decision. Releases **must stay private**, so the repo must not go public while they exist.
- **B7 (budget):**
  - the producer adds about 1–2 Actions minutes a day;
  - the consumer's cost is dominated by the scheduler cadence (cached downloads);
  - storage is about 16.5 MB × days, about 1.4 GB over 84 days, at no charge.

## 10. Implementation plan (after approval)
1. One-off: publish `research-warehouse-frozen-8d54345b` from the scratch copy (owner-approved upload; the hash is checked first).
2. `backend/services/research/warehouse_release.py`: build and verify the manifest, verify a download, and choose a release. Tests are synthetic.
3. Add the producer step to `daily_forecast.yml`, gated `continue-on-error`, with a dry-run flag.
4. Consumer wiring in `research_pregame_pipeline.py` and the record v5 `warehouse_release` field.
5. Tests:
   - tampered gzip, SQLite or manifest;
   - missing release, stale release and quarantined game;
   - the tag never overwritten;
   - the T−90/T−30 pin;
   - v1–v4 still readable.

## 11. Acceptance criteria
- The frozen `8d54345b` release exists, re-downloads, and `--validate` gives `all_ok` from it in a clean runner.
- Two consecutive daily releases exist with distinct tags. Re-running the producer can't overwrite either one.
- Every corruption case in section 6 aborts in tests, and no record is written.
- A replay from a stored tag reproduces a record's predictions bit-for-bit.
- Production `warehouse-latest`, the forecast and site artifacts are unchanged (the production job stays green with the research step failing).
- The protocol hash `bb277d3b…` and the model hashes are unchanged.

## 12. Decisions for the owner
1. Approve **option A** (dated immutable GitHub Releases in this private repo), or choose B.
2. Approve the **one-off upload of the frozen `8d54345b` warehouse**. This is urgent: its only copies are in temporary scratch storage.
3. Turn on GitHub's immutable-releases repository setting (a security setting; the owner changes it).
4. Release cadence and retention: daily, keep forever while referenced (recommended), or weekly plus top-up.
5. Accept the 36 h staleness limit and the T−90 tag pin for T−30.
