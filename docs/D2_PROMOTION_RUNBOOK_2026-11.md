# D2 correction promotion runbook (WP-D.4C Task 3B)

Promotes correction `d2_20261106` (seven ESPN-revised player lines in games
401909922 DET, 401909927 IND and 401909932 PHX) into the `warehouse-latest`
release, and resolves its three `d2_pending_correction` exceptions.
**Game 401909909 is excluded** and the tool refuses a spec that applies it.

- Tool: `backend/scripts/promote_warehouse_correction.py`
- Spec (committed): `backend/data/corrections/d2_20261106/spec.json`
- Archived ESPN evidence: **not in git** (pending licensing review); see
  [Evidence](#evidence-retained-outside-git)
- Tests: `backend/tests/test_promote_warehouse_correction.py`

## Evidence retained outside git

The spec pins the three ESPN summary responses the correction was audited
from, but the responses themselves are not committed. Keep them in private
storage you control, outside the repository, for example
`$HOME/courtgeek-evidence/d2_20261106/payloads/`. Don't add them to the
repo, a release or any public location until the licensing review clears
them.

| File | SHA-256 of the decompressed JSON (pinned in the spec) | SHA-256 of the `.gz` | Retrieved |
|---|---|---|---|
| `payloads/401909922.json.gz` | `08f04ee1ad49bee45d0a1a6653434cde746ed79338e6e43e91c9d78647d3e55f` | `c126ef6a35c084c2da7a690a51858d5f28888ffd099a7e4357e713085edfc3cc` | 2026-11-06T18:17:31Z |
| `payloads/401909927.json.gz` | `29fc1f2107524c0550f7afe81fab9af827a6e935f6b88109c577919100419268` | `0d6ecc0e9ff33d6fe224e7303140d714513a8f7bb600e3b98659c393bc2fdbd5` | 2026-11-06T18:17:32Z |
| `payloads/401909932.json.gz` | `7a232f916f47a83950c9ba87835ff1e72dbfa70f12a698e928701d49fa0a3da7` | `2bdc13c8cec374fbde974118524788487a7b1bb5b6f640925363173fcc014335` | 2026-11-06T18:17:32Z |

Only the first hash column is authoritative. The tool checks it, and checks
every player line against the spec's line hashes. The `.gz` hash identifies
the archived file.

- **CI uses synthetic fixtures only.** It checks that the spec is complete
  and consistent and that the tool fails closed. **It does not verify the
  real corrections:** without the payloads, `TestTheD2RealEvidence` skips
  and says so.
- **Promotion needs the real files.** `promote` verifies them first, before
  it disables the workflow or reads the release. If a file is missing,
  unreadable or doesn't match its hash, it stops with
  `FAILED: authentic ESPN evidence is unavailable …` (exit 1) and changes
  nothing.
- **Re-fetching isn't a substitute.** ESPN can revise a summary again, and a
  re-fetched response won't match the pinned hash. The tool will refuse it,
  and that's the intended result.

Nothing touches GitHub without `--execute`. Promotion requires explicit
owner authorization.

## What the tool guarantees

| Requirement | How |
|---|---|
| Authentic evidence | Every archived payload must match its pinned SHA-256 and line hashes before anything else happens. Missing or altered evidence stops promotion with nothing touched |
| Production SHA-256 verified | `--expect-production-sha256` must equal the release digest and the downloaded bytes |
| Backup | The original asset is renamed to `warehouse-pre-d2_20261106-<UTC>.rollback.sqlite.gz`, never deleted. A verified local copy is kept in the workdir |
| Abort if production changes | Before the swap, the production asset's id **and** digest must equal the ones the candidate was built from |
| Seven-row allowlist | Every line of the three games must carry its audited hash. After ingest, exactly the seven allowlisted rows may differ, only in the allowlisted stat and bookkeeping columns. Only the two player tables may change, and the correction history may only grow by those seven rows |
| Legitimate `resolved_at` | Stamped with the moment the swap completes, then the exact bytes are validated before and after they are written |
| Validation | All 24 checks before (20 known unresolved, 2 provider inconsistencies) and after (17, 2 and 3 resolved), with the zero-minute baseline at 227 of 227 |
| Upload verified | The staged asset is downloaded and hashed before the swap, and the published asset is downloaded, hashed and fully validated after |
| Rollback | Any failure after the swap begins renames the original back and restores the manifest. A rollback that can't complete leaves the daily workflow **disabled** |
| Conflicting daily runs | The workflow is disabled first, then the tool requires zero queued or running runs, and checks again right before the swap. A disabled workflow cannot be dispatched by hand either |

### Publication window
The warehouse lives in a release while the manifest lives in git, so the two
can't be published atomically.

- **Warehouse:** the swap is two rename calls. Between them no
  `warehouse.sqlite.gz` exists, and the daily restore step **fails closed**
  in that gap (it exits; it does not rebuild). The workflow is also
  disabled throughout.
- **Manifest:** from the swap until you push the manifest commit, `main`
  still lists the three entries as open. A player-checks run against
  production in that window reports 3 **stale** entries, which fails closed.
  Nothing automated reads those entries: the daily run doesn't pass
  `--player-checks`, and the matchups build reads only the unavailable-game
  and identity lists, which don't change.
- **Link between them:** each resolution records `base_sha256` and
  `candidate_sha256`, which tie the manifest to the release it resolves.

## Preflight

```bash
cd "nba_predictor"
```

Point `EVIDENCE` at the directory that holds `payloads/` (see
[Evidence](#evidence-retained-outside-git)):

```bash
EVIDENCE="$HOME/courtgeek-evidence/d2_20261106"
```

```bash
COURTGEEK_D2_EVIDENCE_DIR="$EVIDENCE" COURTGEEK_REQUIRE_D2_EVIDENCE=1 .venv/bin/python -m pytest backend/tests/test_promote_warehouse_correction.py -q
```

This must pass with no skips. It is the check that the real ESPN payloads
are present and match the spec.

```bash
git status --short
```

```bash
.venv/bin/python -m pytest backend/tests -q
```

```bash
gh release view warehouse-latest --json assets -q '.assets[]|[.id,.name,.digest,.updatedAt]|@tsv'
```

Record the `warehouse.sqlite.gz` digest without its `sha256:` prefix as `PROD_SHA`.

```bash
gh run list --workflow daily_forecast.yml --limit 5 --json status,conclusion,createdAt
```

Every run must show `completed`. Promote in a quiet window: scheduled runs
have been starting several hours after their 04:30 ET cron time.

Then do a dry run against a local mirror of exactly that asset:

```bash
DRY=$(mktemp -d) && gh release download warehouse-latest --pattern warehouse.sqlite.gz --dir "$DRY/dl" && shasum -a 256 "$DRY/dl/warehouse.sqlite.gz" && cp backend/data/coverage/player_game_gaps.json "$DRY/manifest.json"
```

```bash
.venv/bin/python -c "import sys; from pathlib import Path; from backend.scripts.promote_warehouse_correction import LocalRelease; LocalRelease(Path(sys.argv[1])/'release').seed(Path(sys.argv[1])/'dl/warehouse.sqlite.gz', 'warehouse.sqlite.gz')" "$DRY"
```

```bash
.venv/bin/python -m backend.scripts.promote_warehouse_correction promote --local-release "$DRY/release" --spec backend/data/corrections/d2_20261106/spec.json --evidence "$EVIDENCE" --workdir "$DRY/work" --manifest "$DRY/manifest.json" --expect-production-sha256 "$PROD_SHA"
```

The dry run must start with `evidence_verified {'payloads': 3}`, end at step
16 (`workflow_enabled`) and print a promotion record with `changed_rows: 7`.

## Execution (needs authorization)

Use a workdir outside the repo and keep it: it holds the journal, the
verified backup and the promotion record.

```bash
WORK="$HOME/courtgeek-promotions/d2_20261106-$(date -u +%Y%m%dT%H%M%SZ)"
```

```bash
.venv/bin/python -m backend.scripts.promote_warehouse_correction promote --execute --spec backend/data/corrections/d2_20261106/spec.json --evidence "$EVIDENCE" --workdir "$WORK" --expect-production-sha256 "$PROD_SHA"
```

This writes the resolved manifest to
`backend/data/coverage/player_game_gaps.json` in the working tree. Exit code
0 means published and verified. Exit code 1 means it aborted, and the last
journal step says whether anything had been published (if so, it was
rolled back).

## Verification

```bash
gh release view warehouse-latest --json assets -q '.assets[]|[.name,.digest]|@tsv'
```

`warehouse.sqlite.gz` must show the record's `candidate_sha256`, and the
`warehouse-pre-d2_20261106-…rollback.sqlite.gz` asset must show `PROD_SHA`.

```bash
.venv/bin/python -m backend.scripts.promote_warehouse_correction verify --execute --spec backend/data/corrections/d2_20261106/spec.json --workdir "$WORK"
```

```bash
gh workflow view daily_forecast.yml --json state -q .state
```

The state must be `active`.

```bash
git diff backend/data/coverage/player_game_gaps.json
```

Only the three D2 entries may change, each to `resolved` with a
`resolution`. Commit the manifest (the spec and the tool are already
committed), then push. Do not commit the payloads unless the licensing
review has cleared them.

After the **next** daily run, run `verify --execute` again. It proves the run
restored the corrected warehouse and did not publish over it with an older
copy.

## Rollback

Rollback is automatic inside `promote`. To do it by hand, valid only
**before** the next daily run publishes:

```bash
.venv/bin/python -m backend.scripts.promote_warehouse_correction rollback --execute --journal "$WORK/journal.json"
```

```bash
gh workflow enable daily_forecast.yml
```

- **Manifest already committed:** if the manifest commit was already made
  or pushed, revert it as well. Rollback only restores the working-tree
  file.
- **A daily run has published over the promotion:** rollback refuses,
  because restoring the backup would discard that run's games. Fix forward
  instead.
- **The tool left the workflow disabled** (`rollback_failed_workflow_left_disabled`
  in the journal): list the assets and repair them by renaming, then
  re-enable the workflow.

```bash
gh api repos/Bsmit3021/CourtGeek-/releases/tags/warehouse-latest --jq '.assets[]|[.id,.name,.digest]|@tsv'
```

```bash
gh api -X PATCH repos/Bsmit3021/CourtGeek-/releases/assets/ASSET_ID -f name=warehouse.sqlite.gz
```

If no release asset holds the original, the journal's `backup_path` is a
verified local copy (its SHA-256 equals `PROD_SHA`). Upload it under the
backup name, then rename it.
