# Step 8D.3F-B3: frozen pregame prediction intervals (RESEARCH_ONLY)

**Verdict:** B3 works in code. Each new record (`pregame-prediction-4`) carries frozen 50/80/90% intervals, conditional on the player playing, for minutes, PTS, REB and AST. On development validation they reproduce the stored 8D.2 results exactly.

**One blocker remains (B3-a):** the prospective protocol that hash-pins the interval offsets is still untracked in Git. A tracked-only checkout therefore refuses inference, which is the intended fail-closed behaviour. The owner resolves this with activation step 1: commit the protocol. Nothing was refit, recalibrated or committed.

## Method (frozen; nothing selected here)
| Item | Value |
|---|---|
| Method | `frozen_val_early_abs_conformal` (the only usable 8D.2 candidate; the quantile/CQR models were never stored) |
| Centre | Frozen LightGBM conditional point. Minutes: 8C.1 L1 **median**. PTS/REB/AST: 8C.2 `l2_full` |
| Offsets | ±q, where q is the split-conformal \|residual\| quantile fitted on 8D.2 `val_early` |
| Postprocessing | Taken from 8D.2 `evaluate()` and the only rule applied: lower = max(point − q, 0); upper = max(point + q, 0, lower). A `lower_clipped_at_zero` flag is recorded |
| Calibration version | `step8d2-8d54345b` |
| Source | `player_uncertainty/step8d2-8d54345b/intervals.json`, SHA-256 `72d0a500…1fe7` |
| Unconditional intervals | **Unavailable.** No P(play)-mixed distribution was validated, and conditional bounds are never multiplied by P(play) |

| q | 50% | 80% | 90% |
|---|---|---|---|
| Minutes | 3.755 | 7.431 | 10.257 |
| PTS | 3.684 | 7.075 | 9.461 |
| REB | 1.535 | 2.946 | 4.016 |
| AST | 1.059 | 2.008 | 2.853 |

## Artifact verification (`verify_intervals`, which refuses on any failure)
The SHA-256 of `intervals.json` must equal both:
- the prospective protocol's `interval_source_sha256`;
- the entry in 8D.2 `artifact_hashes.json`.

The protocol's canonical hash must equal `PROTOCOL_SHA256` (`bb277d3b…`). The protocol's offsets must equal the source offsets. Every offset pair must be symmetric, finite and widen with the level. If a file is missing, the result is `InferenceRefused`, and the file is never regenerated.

## Development validation (warehouse `8d54345b`, 8D.2 `val_late` played rows, n = 8,316 per stat)
6,033 test rows were dropped unread. Every value below equals `intervals.json` exactly (tolerance 1e-9). All 33,264 intervals were valid, nested and nonnegative.

| Coverage / mean width | 50% | 80% | 90% |
|---|---|---|---|
| Minutes | 0.476 / 7.51 | 0.771 / 14.73 | 0.886 / 20.14 |
| PTS | 0.488 / 7.31 | 0.785 / 13.43 | 0.891 / 17.27 |
| REB | 0.506 / 3.05 | 0.806 / 5.60 | 0.900 / 7.25 |
| AST | 0.505 / 2.07 | 0.779 / 3.64 | 0.893 / 4.82 |

These are the historical 8D.2 figures. Minutes 80% coverage (0.771) is 0.029 below nominal, just inside the ±0.03 tolerance. Prospective coverage is decided only by the protocol.

## Player eligibility (offline replay of game 401909957 DEN at HOU; `offline_replay`, never authentic)
- **Minutes:** 4 of 34 candidates have intervals.
- **PTS/REB/AST:** 0. The HOU opponent history is missing, as in 8D.3D and B2.
- **Every other case:** `no_conditional_prediction`.
- **Example:** athlete 3978, minutes median 23.13.
  - 50% interval: [19.37, 26.88]
  - 80% interval: [15.70, 30.56]
  - 90% interval: [12.87, 33.38]

## Abstention reasons
- `no_conditional_prediction`: the player has no LightGBM conditional value.
- `interval_calibration_unavailable`: no verified calibration was loaded.
- `interval_calibration_missing_for_stat`: the calibration has no offsets for that stat.

## Unsupported cases
- **No unconditional or availability-mixed intervals.** These need a new protocol version.
- **No 8B-baseline intervals.** The protocol scores interval coverage for the LightGBM pipeline only.
- **No subgroup-specific offsets.** Coverage is low for rotation players and high for low-minute and DNP-history players. 8D.2 reported this, and it is not corrected.

## Remaining blockers
- **B3-a:** commit `backend/data/research/prospective/` and `prospective_protocol.py` (owner, activation step 1).
- **B4–B7:** unchanged.
