# threshold-protocol-1 — frozen threshold-probability protocol (RESEARCH_ONLY)

The reproducible home of the WP-F.3B freeze, mirroring the `protocol-1/`
convention next to it. Nothing here is published, served or marked validated.

Point the pipeline at this directory:

    python -m backend.scripts.research_threshold_prospective verify \
        --protocol-dir backend/data/research/prospective/threshold-protocol-1 --load-models

    python -m backend.scripts.research_prospective_cycle ... \
        --threshold-protocol-dir backend/data/research/prospective/threshold-protocol-1

## Identities (all re-verified from these files)

| Item | Value |
|---|---|
| `freeze_sha256` (canonical document) | `8802f0f605331472bdac1790e52c9da0f53af97c1ab14b173eb3ca18a7d7e7f7` |
| `protocol_sha256` | `b7cc35e4391192f3eab33b27598d1a73dd8d1c424e9c00f1592e7768a11269c2` |
| WP-F.3 evaluation freeze | `1a76861634bba62794002f4522f78ef8673f296c0346e7ef121ac78a2ea3f552` |
| `pts` booster | `de208d1fe1fa45dcbe92210a3312e5d6799cb407b565cf7184274fb8dd872c00` |
| `reb` booster | `70551e9bd6dce5851b0bd58f233d623c796bc63f936da7e6af485816623fd2d4` |
| `ast` booster | `8e1853524e5a38490a994f2df8166a43ea9f2b10bbd1e93443f720fa10500aad` |
| arm / calibration | `no_minutes_all_train` / `none` (identity) |
| training cutoff | `2026-01-01T01:00:00+00:00` |
| correction spec | `d2_20261106` (`52bf3912...`) |
| grids | pts 28, reb 11, ast 8 half-point thresholds |
| preserved WP-F.3 verdicts | pts PASS, reb PASS, ast PASS |

The two digests are **canonical-document** digests, not file digests, so
`shasum` on `freeze.json` will not match `FREEZE_SHA256`. Verify with the
`verify` subcommand above, which is what the issuer itself uses.

## Public serving quarantine

`pts` 3.5 through 13.5 — eleven thresholds — are quarantined from public
serving: the owner directed 6.5–10.5, and 3.5, 4.5, 5.5, 11.5, 12.5 and 13.5
also exceeded ECE 0.03 on the WP-F.3 holdout. 17 of 28 PTS thresholds remain
publicly eligible. All 28 continue to be collected and evaluated privately.
`reb` and `ast` have no quarantined thresholds; their exceedances were at
subgroup level only, and the subgroup ECE gate covers them.

## On the `provenance` paths inside `freeze.json`

`provenance.evaluation_freeze_dir` and `provenance.evaluation_report` name the
scratchpad paths where the freeze was performed on 2026-11-24. Those paths are
temporary and will disappear. They are **not** edited to point here, because the
freeze document is sealed by `freeze_sha256` and rewriting it after the fact is
exactly what the freeze exists to prevent. The authoritative identity is the
digest set above, and both referenced artifacts are preserved verbatim in
`wp-f3-evaluation/`.

## wp-f3-evaluation/

The WP-F.3 independent evaluation this freeze rests on: `evaluation.json` (the
report), `evaluation_freeze.json` (the criteria, frozen and hashed before the
test split was read) and `EVALUATION_FREEZE_SHA256`. Kept so the preserved
PASS verdicts can be audited without the scratchpad.

## Not here

The 65 MB frozen modeling warehouse (`research-warehouse-frozen-8d54345b`,
sqlite `8d54345b9e6f...`) stays out of Git, per the repository's existing rule
that the warehouse is a release asset. It is restored by the workflow.
