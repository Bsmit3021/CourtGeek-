# Step 8D.2 uncertainty and calibration research — RESEARCH_ONLY

Development data only. Test split spent (Step 8D.1) and dropped unread. Frozen models unchanged; every method below is a new research candidate. Evaluation set: val_late (validation rows from 2026-02-20T12:00:00+00:00).

## Conditional-on-playing intervals (val_late)

### minutes (n val_late 8,316)

| Method | 50% cov [95% CI] / width | 80% cov [95% CI] / width | 90% cov [95% CI] / width |
|---|---|---|---|
| frozen_train_residuals_in_sample | 0.463 [0.449, 0.476] / 7.28 | 0.774 [0.762, 0.786] / 14.73 | 0.880 [0.870, 0.889] / 19.74 |
| frozen_val_early_residual_asymmetric | 0.475 [0.461, 0.488] / 7.51 | 0.773 [0.761, 0.785] / 14.77 | 0.886 [0.876, 0.895] / 20.14 |
| frozen_val_early_abs_conformal | 0.476 [0.463, 0.488] / 7.51 | 0.771 [0.759, 0.783] / 14.73 | 0.886 [0.876, 0.895] / 20.14 |
| refit_point_trainfold_residual | 0.475 [0.461, 0.488] / 7.48 | 0.784 [0.771, 0.795] / 15.03 | 0.886 [0.877, 0.896] / 20.07 |
| lgbm_quantile_raw | 0.487 [0.474, 0.500] / 8.35 | 0.795 [0.783, 0.806] / 16.30 | 0.897 [0.888, 0.907] / 21.48 |
| lgbm_quantile_cqr_trainfold | 0.477 [0.465, 0.491] / 8.18 | 0.780 [0.768, 0.792] / 15.89 | 0.894 [0.885, 0.904] / 21.32 |
| lgbm_quantile_cqr_val_early | 0.472 [0.460, 0.485] / 8.07 | 0.767 [0.755, 0.778] / 15.49 | 0.883 [0.873, 0.894] / 20.82 |

### pts (n val_late 8,316)

| Method | 50% cov [95% CI] / width | 80% cov [95% CI] / width | 90% cov [95% CI] / width |
|---|---|---|---|
| frozen_train_residuals_in_sample | 0.485 [0.474, 0.496] / 7.04 | 0.797 [0.787, 0.805] / 13.97 | 0.892 [0.885, 0.899] / 18.22 |
| frozen_val_early_residual_asymmetric | 0.487 [0.475, 0.498] / 7.12 | 0.789 [0.779, 0.797] / 13.75 | 0.883 [0.875, 0.889] / 17.58 |
| frozen_val_early_abs_conformal | 0.488 [0.476, 0.500] / 7.31 | 0.785 [0.776, 0.793] / 13.43 | 0.891 [0.883, 0.897] / 17.27 |
| refit_point_trainfold_residual | 0.496 [0.485, 0.507] / 7.24 | 0.805 [0.796, 0.813] / 14.27 | 0.904 [0.897, 0.910] / 18.73 |
| lgbm_quantile_raw | 0.489 [0.478, 0.499] / 8.09 | 0.809 [0.800, 0.818] / 15.40 | 0.903 [0.895, 0.909] / 19.39 |
| lgbm_quantile_cqr_trainfold | 0.489 [0.478, 0.499] / 8.09 | 0.811 [0.801, 0.819] / 15.40 | 0.905 [0.898, 0.911] / 19.39 |
| lgbm_quantile_cqr_val_early | 0.493 [0.482, 0.503] / 8.11 | 0.809 [0.800, 0.818] / 15.40 | 0.903 [0.895, 0.909] / 19.39 |

### reb (n val_late 8,316)

| Method | 50% cov [95% CI] / width | 80% cov [95% CI] / width | 90% cov [95% CI] / width |
|---|---|---|---|
| frozen_train_residuals_in_sample | 0.503 [0.491, 0.514] / 2.95 | 0.797 [0.789, 0.806] / 5.67 | 0.890 [0.882, 0.897] / 7.28 |
| frozen_val_early_residual_asymmetric | 0.508 [0.497, 0.519] / 2.98 | 0.803 [0.794, 0.812] / 5.79 | 0.903 [0.897, 0.910] / 7.57 |
| frozen_val_early_abs_conformal | 0.506 [0.495, 0.516] / 3.05 | 0.806 [0.797, 0.815] / 5.60 | 0.900 [0.893, 0.907] / 7.25 |
| refit_point_trainfold_residual | 0.510 [0.499, 0.521] / 2.98 | 0.808 [0.799, 0.817] / 5.83 | 0.896 [0.889, 0.903] / 7.45 |
| lgbm_quantile_raw | 0.486 [0.475, 0.497] / 3.23 | 0.805 [0.797, 0.814] / 6.14 | 0.896 [0.889, 0.903] / 7.83 |
| lgbm_quantile_cqr_trainfold | 0.501 [0.490, 0.512] / 3.26 | 0.810 [0.801, 0.818] / 6.14 | 0.898 [0.891, 0.905] / 7.83 |
| lgbm_quantile_cqr_val_early | 0.511 [0.500, 0.522] / 3.27 | 0.805 [0.797, 0.814] / 6.14 | 0.896 [0.889, 0.903] / 7.83 |

### ast (n val_late 8,316)

| Method | 50% cov [95% CI] / width | 80% cov [95% CI] / width | 90% cov [95% CI] / width |
|---|---|---|---|
| frozen_train_residuals_in_sample | 0.495 [0.485, 0.506] / 1.94 | 0.775 [0.766, 0.782] / 3.75 | 0.882 [0.876, 0.889] / 4.97 |
| frozen_val_early_residual_asymmetric | 0.502 [0.492, 0.511] / 1.99 | 0.781 [0.772, 0.788] / 3.86 | 0.888 [0.881, 0.894] / 5.12 |
| frozen_val_early_abs_conformal | 0.505 [0.495, 0.515] / 2.07 | 0.779 [0.771, 0.787] / 3.64 | 0.893 [0.887, 0.900] / 4.82 |
| refit_point_trainfold_residual | 0.499 [0.489, 0.508] / 1.96 | 0.782 [0.774, 0.790] / 3.81 | 0.888 [0.882, 0.894] / 5.06 |
| lgbm_quantile_raw | 0.452 [0.439, 0.463] / 2.25 | 0.853 [0.845, 0.860] / 4.40 | 0.934 [0.928, 0.940] / 5.62 |
| lgbm_quantile_cqr_trainfold | 0.552 [0.541, 0.563] / 2.28 | 0.853 [0.845, 0.860] / 4.40 | 0.934 [0.928, 0.940] / 5.62 |
| lgbm_quantile_cqr_val_early | 0.552 [0.541, 0.563] / 2.28 | 0.853 [0.845, 0.860] / 4.40 | 0.934 [0.928, 0.940] / 5.62 |

## Expected-value decile calibration (val_late, fitted on val_early)

| Stat | Method | Gap ratio | RMSE | Bias |
|---|---|---|---|---|
| minutes | frozen_pipeline_raw | 0.0730 | 8.4532 | +0.289 |
| minutes | linear_val_early | 0.0367 | 8.4227 | +0.040 |
| minutes | isotonic_val_early | 0.0566 | 8.4445 | -0.200 |
| minutes | conditional_mean_shift_val_early | 0.0747 | 8.4511 | +0.240 |
| pts | frozen_pipeline_raw | 0.0473 | 6.3002 | -0.010 |
| pts | linear_val_early | 0.0655 | 6.3022 | -0.150 |
| pts | isotonic_val_early | 0.0791 | 6.3230 | -0.361 |
| pts | conditional_mean_shift_val_early | 0.0524 | 6.3003 | -0.043 |
| reb | frozen_pipeline_raw | 0.0651 | 2.5654 | +0.044 |
| reb | linear_val_early | 0.0456 | 2.5652 | -0.016 |
| reb | isotonic_val_early | 0.0790 | 2.5767 | -0.094 |
| reb | conditional_mean_shift_val_early | 0.0575 | 2.5651 | +0.022 |
| ast | frozen_pipeline_raw | 0.0464 | 1.8761 | +0.010 |
| ast | linear_val_early | 0.0360 | 1.8760 | -0.014 |
| ast | isotonic_val_early | 0.0998 | 1.8828 | -0.088 |
| ast | conditional_mean_shift_val_early | 0.0462 | 1.8761 | +0.009 |

## P(play) (val_late)

| Method | Log loss | ECE |
|---|---|---|
| frozen_8c3_calibrated | 0.35357 | 0.0150 |
| platt_on_top_val_early | 0.35279 | 0.0109 |
| isotonic_on_top_val_early | 0.35409 | 0.0103 |

## L1 median minutes vs expected minutes (validation played rows)

Mean observed 22.579, mean predicted 22.602, mean residual -0.024, median residual -0.103, skewness 0.147.

