# Step 8C.2 LightGBM PTS / REB / AST — RESEARCH_ONLY, provisional

- Warehouse SQLite `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`
- Feature schema `245f67da0abf978e5a5a0ac4183915c96376b11c0a86cab94628c96f3b85a199`
- Minutes model `f3f7bfa4f95151ef52987cd076c934f9de2122b00886b817256fc959d496aa41` (Step 8C.1 match: True); LightGBM 4.7.0
- Splits match Step 8B: True; test **not evaluated**
- L1 = absolute-error loss (a median), tuned by inner-holdout MAE; L2 = squared-error loss (a mean), tuned by inner-holdout RMSE. No choice between them uses the test split.

Values are the warehouse's current values, which can include ESPN corrections published after a game. observed_at is a local ingest clock and the 2024-25 and 2025-26 seasons were backfilled long after they were played, so the data cannot be replayed as known on the day. Corrections are rare (8 archived rows of 73,448) and touch only post-game box-score values.

## Minutes projections (validation)

| Model | MAE | RMSE | Bias |
|---|---|---|---|
| lightgbm | 4.9206 | 6.4648 | +0.0235 |
| linear_blend | 4.9785 | 6.4623 | -0.0557 |
| minutes_l5 | 5.0694 | 6.6691 | -0.1391 |

LightGBM − blend: MAE -0.0579 [-0.0792, -0.0376], RMSE +0.0025 [-0.0207, +0.0261].
Out-of-fold on training rows (27,180): LightGBM MAE 5.0269, blend 5.0675, L5 5.1580.

## PTS (validation, n=15,132)

Training rows with a projection: 27,180 of 32,992. Strongest baseline by MAE `pts_rate_l10_x_pred_minutes_blend`, by RMSE `pts_linear_blend`; Step 8B selected `pts_l10`.

| Model | MAE | RMSE | Bias |
|---|---|---|---|
| lightgbm_l1_full | 4.6214 | 6.1118 | -0.8478 |
| lightgbm_l1_no_minutes_projection | 4.6276 | 6.1151 | -0.8316 |
| lightgbm_l1_no_opponent | 4.6346 | 6.1292 | -0.8550 |
| lightgbm_l2_full | 4.6514 | 6.0431 | -0.0812 |
| pts_rate_l10_x_pred_minutes_blend | 4.6536 | 6.0808 | -0.1750 |
| lightgbm_l2_no_minutes_projection | 4.6578 | 6.0440 | -0.0684 |
| pts_rate_l10_x_pred_minutes_lgbm | 4.6678 | 6.1139 | -0.0519 |
| lightgbm_l2_no_opponent | 4.6710 | 6.0583 | -0.0550 |
| pts_linear_blend | 4.6714 | 6.0717 | -0.0802 |
| pts_l10 | 4.6838 | 6.1359 | -0.1616 |
| pts_rate_l10_x_minutes | 4.6851 | 6.1380 | -0.1552 |
| pts_rate_l5_x_pred_minutes_blend | 4.7888 | 6.2588 | -0.1498 |
| pts_rate_l5_x_pred_minutes_lgbm | 4.8042 | 6.2978 | -0.0224 |
| pts_l5 | 4.8196 | 6.3182 | -0.1262 |
| pts_rate_l5_x_minutes | 4.8196 | 6.3182 | -0.1262 |
| pts_rate_l3_x_pred_minutes_blend | 4.9493 | 6.4729 | -0.1565 |
| pts_rate_l3_x_minutes | 4.9686 | 6.5209 | -0.1417 |
| pts_rate_l3_x_pred_minutes_lgbm | 4.9700 | 6.5175 | -0.0255 |
| pts_l3 | 4.9955 | 6.5613 | -0.1091 |

| Comparison (Δ = first − second) | Δ MAE [95% CI] | Δ RMSE [95% CI] |
|---|---|---|
| L1 full − strongest MAE `pts_rate_l10_x_pred_minutes_blend` | -0.0322 [-0.0515, -0.0135] | +0.0310 [+0.0106, +0.0519] |
| L1 full − strongest RMSE `pts_linear_blend` | -0.0500 [-0.0708, -0.0305] | +0.0401 [+0.0185, +0.0607] |
| L1 full − 8B selected | -0.0624 [-0.0844, -0.0419] | -0.0241 [-0.0476, -0.0012] |
| L1 full − L1 without minutes projection | -0.0061 [-0.0125, +0.0001] | -0.0032 [-0.0102, +0.0034] |
| L1 full − L1 without opponent | -0.0132 [-0.0206, -0.0063] | -0.0173 [-0.0252, -0.0099] |
| L2 full − strongest MAE `pts_rate_l10_x_pred_minutes_blend` | -0.0022 [-0.0193, +0.0141] | -0.0377 [-0.0571, -0.0191] |
| L2 full − strongest RMSE `pts_linear_blend` | -0.0201 [-0.0356, -0.0053] | -0.0287 [-0.0454, -0.0130] |
| L2 full − 8B selected | -0.0324 [-0.0531, -0.0121] | -0.0928 [-0.1172, -0.0704] |
| L2 full − L2 without minutes projection | -0.0064 [-0.0119, -0.0004] | -0.0009 [-0.0071, +0.0056] |
| L2 full − L2 without opponent | -0.0196 [-0.0257, -0.0140] | -0.0152 [-0.0221, -0.0086] |
| L1 full − L2 full | -0.0300 [-0.0465, -0.0132] | +0.0688 [+0.0531, +0.0840] |

L1 full, top features by gain: pts_rate_l10_x_pred_minutes 0.461, pts_l10_mean 0.320, pts_rate_l5_x_pred_minutes 0.072, pred_minutes_lgbm 0.030, minutes_l3_mean 0.023, pred_minutes_blend 0.022, pts_l3_mean 0.009, pts_l5_mean 0.008

L2 full, top features by gain: pts_rate_l10_x_pred_minutes 0.451, pts_l10_mean 0.413, pts_rate_l5_x_pred_minutes 0.061, pred_minutes_lgbm 0.016, minutes_l3_mean 0.009, pts_l5_mean 0.007, pred_minutes_blend 0.007, ast_l10_mean 0.004

L1 full vs `pts_rate_l10_x_pred_minutes_blend` by subgroup (MAE)

| Subgroup | n | L1 | Baseline | Δ |
|---|---|---|---|---|
| away | 7,518 | 4.7078 | 4.7509 | -0.0431 |
| back_to_back | 2,625 | 4.7698 | 4.7596 | +0.0101 |
| home | 7,614 | 4.5361 | 4.5575 | -0.0214 |
| later_season | 15,132 | 4.6214 | 4.6536 | -0.0322 |
| low_minutes_l10 | 3,142 | 3.3073 | 3.3748 | -0.0675 |
| minutes_l10_10_20 | 4,071 | 3.8630 | 3.9163 | -0.0533 |
| minutes_l10_20_30 | 6,275 | 4.8459 | 4.8512 | -0.0053 |
| minutes_l10_30_plus | 3,283 | 5.8920 | 5.9349 | -0.0430 |
| minutes_l10_lt10 | 1,503 | 2.9632 | 3.0268 | -0.0636 |
| regular_season | 15,132 | 4.6214 | 4.6536 | -0.0322 |
| rested | 12,507 | 4.5903 | 4.6313 | -0.0410 |
| rotation_minutes_l10 | 11,990 | 4.9658 | 4.9887 | -0.0229 |
| same_team_l10 | 14,305 | 4.6523 | 4.6834 | -0.0311 |
| team_changed_l10 | 827 | 4.0879 | 4.1382 | -0.0503 |

L2 full vs `pts_linear_blend` by subgroup (RMSE)

| Subgroup | n | L2 | Baseline | Δ |
|---|---|---|---|---|
| away | 7,518 | 6.1468 | 6.1698 | -0.0231 |
| back_to_back | 2,625 | 6.1805 | 6.2229 | -0.0425 |
| home | 7,614 | 5.9389 | 5.9733 | -0.0344 |
| later_season | 15,132 | 6.0431 | 6.0717 | -0.0287 |
| low_minutes_l10 | 3,142 | 4.5257 | 4.5642 | -0.0385 |
| minutes_l10_10_20 | 4,071 | 5.0504 | 5.0952 | -0.0448 |
| minutes_l10_20_30 | 6,275 | 6.1321 | 6.1617 | -0.0295 |
| minutes_l10_30_plus | 3,283 | 7.5451 | 7.5624 | -0.0173 |
| minutes_l10_lt10 | 1,503 | 4.1517 | 4.1731 | -0.0213 |
| regular_season | 15,132 | 6.0431 | 6.0717 | -0.0287 |
| rested | 12,507 | 6.0138 | 6.0395 | -0.0257 |
| rotation_minutes_l10 | 11,990 | 6.3813 | 6.4084 | -0.0271 |
| same_team_l10 | 14,305 | 6.0704 | 6.1019 | -0.0315 |
| team_changed_l10 | 827 | 5.5497 | 5.5250 | +0.0246 |

## REB (validation, n=15,132)

Training rows with a projection: 27,180 of 32,992. Strongest baseline by MAE `reb_rate_l10_x_pred_minutes_lgbm`, by RMSE `reb_linear_blend`; Step 8B selected `reb_rate_l10_x_minutes`.

| Model | MAE | RMSE | Bias |
|---|---|---|---|
| lightgbm_l1_full | 1.8981 | 2.5544 | -0.3468 |
| lightgbm_l1_no_opponent | 1.9014 | 2.5581 | -0.3296 |
| lightgbm_l1_no_minutes_projection | 1.9024 | 2.5565 | -0.3452 |
| lightgbm_l2_full | 1.9226 | 2.5224 | +0.0077 |
| lightgbm_l2_no_minutes_projection | 1.9253 | 2.5261 | +0.0060 |
| reb_rate_l10_x_pred_minutes_lgbm | 1.9279 | 2.5468 | +0.0070 |
| lightgbm_l2_no_opponent | 1.9293 | 2.5291 | +0.0183 |
| reb_rate_l10_x_pred_minutes_blend | 1.9338 | 2.5464 | -0.0066 |
| reb_linear_blend | 1.9340 | 2.5394 | -0.0041 |
| reb_rate_l10_x_minutes | 1.9380 | 2.5669 | -0.0232 |
| reb_l10 | 1.9390 | 2.5640 | -0.0272 |
| reb_rate_l5_x_pred_minutes_lgbm | 1.9823 | 2.6244 | -0.0019 |
| reb_l5 | 1.9884 | 2.6392 | -0.0329 |
| reb_rate_l5_x_minutes | 1.9884 | 2.6392 | -0.0329 |
| reb_rate_l5_x_pred_minutes_blend | 1.9903 | 2.6235 | -0.0150 |
| reb_rate_l3_x_pred_minutes_lgbm | 2.0602 | 2.7302 | -0.0030 |
| reb_rate_l3_x_minutes | 2.0653 | 2.7417 | -0.0356 |
| reb_rate_l3_x_pred_minutes_blend | 2.0663 | 2.7271 | -0.0169 |
| reb_l3 | 2.0750 | 2.7585 | -0.0313 |

| Comparison (Δ = first − second) | Δ MAE [95% CI] | Δ RMSE [95% CI] |
|---|---|---|
| L1 full − strongest MAE `reb_rate_l10_x_pred_minutes_lgbm` | -0.0298 [-0.0389, -0.0209] | +0.0075 [-0.0038, +0.0188] |
| L1 full − strongest RMSE `reb_linear_blend` | -0.0360 [-0.0450, -0.0271] | +0.0149 [+0.0050, +0.0243] |
| L1 full − 8B selected | -0.0400 [-0.0499, -0.0303] | -0.0126 [-0.0253, -0.0005] |
| L1 full − L1 without minutes projection | -0.0043 [-0.0077, -0.0011] | -0.0022 [-0.0061, +0.0018] |
| L1 full − L1 without opponent | -0.0034 [-0.0068, +0.0000] | -0.0038 [-0.0086, +0.0008] |
| L2 full − strongest MAE `reb_rate_l10_x_pred_minutes_lgbm` | -0.0053 [-0.0118, +0.0014] | -0.0244 [-0.0323, -0.0164] |
| L2 full − strongest RMSE `reb_linear_blend` | -0.0115 [-0.0174, -0.0060] | -0.0170 [-0.0249, -0.0100] |
| L2 full − 8B selected | -0.0155 [-0.0235, -0.0075] | -0.0446 [-0.0540, -0.0353] |
| L2 full − L2 without minutes projection | -0.0027 [-0.0059, +0.0002] | -0.0038 [-0.0079, +0.0000] |
| L2 full − L2 without opponent | -0.0067 [-0.0098, -0.0036] | -0.0067 [-0.0109, -0.0026] |
| L1 full − L2 full | -0.0245 [-0.0317, -0.0174] | +0.0320 [+0.0243, +0.0396] |

L1 full, top features by gain: reb_rate_l10_x_pred_minutes 0.499, reb_l10_mean 0.239, reb_rate_l5_x_pred_minutes 0.072, minutes_l3_mean 0.026, reb_l5_mean 0.018, opp_allowed_reb_l10 0.011, reb_per_min_l10 0.009, games_with_team 0.009

L2 full, top features by gain: reb_rate_l10_x_pred_minutes 0.541, reb_l10_mean 0.286, reb_rate_l5_x_pred_minutes 0.091, reb_l5_mean 0.013, reb_l3_mean 0.010, reb_per_min_l10 0.006, opp_allowed_reb_l10 0.006, minutes_l3_mean 0.006

L1 full vs `reb_rate_l10_x_pred_minutes_lgbm` by subgroup (MAE)

| Subgroup | n | L1 | Baseline | Δ |
|---|---|---|---|---|
| away | 7,518 | 1.9268 | 1.9585 | -0.0317 |
| back_to_back | 2,625 | 1.9476 | 1.9826 | -0.0350 |
| home | 7,614 | 1.8696 | 1.8976 | -0.0280 |
| later_season | 15,132 | 1.8981 | 1.9279 | -0.0298 |
| low_minutes_l10 | 3,142 | 1.5562 | 1.5977 | -0.0415 |
| minutes_l10_10_20 | 4,071 | 1.7800 | 1.8120 | -0.0320 |
| minutes_l10_20_30 | 6,275 | 1.9681 | 1.9964 | -0.0283 |
| minutes_l10_30_plus | 3,283 | 2.1373 | 2.1730 | -0.0357 |
| minutes_l10_lt10 | 1,503 | 1.4026 | 1.4200 | -0.0174 |
| regular_season | 15,132 | 1.8981 | 1.9279 | -0.0298 |
| rested | 12,507 | 1.8877 | 1.9164 | -0.0287 |
| rotation_minutes_l10 | 11,990 | 1.9876 | 2.0144 | -0.0268 |
| same_team_l10 | 14,305 | 1.9113 | 1.9397 | -0.0284 |
| team_changed_l10 | 827 | 1.6696 | 1.7235 | -0.0539 |

L2 full vs `reb_linear_blend` by subgroup (RMSE)

| Subgroup | n | L2 | Baseline | Δ |
|---|---|---|---|---|
| away | 7,518 | 2.5656 | 2.5853 | -0.0197 |
| back_to_back | 2,625 | 2.5961 | 2.6019 | -0.0059 |
| home | 7,614 | 2.4790 | 2.4933 | -0.0143 |
| later_season | 15,132 | 2.5224 | 2.5394 | -0.0170 |
| low_minutes_l10 | 3,142 | 2.1936 | 2.2193 | -0.0257 |
| minutes_l10_10_20 | 4,071 | 2.4112 | 2.4456 | -0.0345 |
| minutes_l10_20_30 | 6,275 | 2.5885 | 2.6018 | -0.0133 |
| minutes_l10_30_plus | 3,283 | 2.7268 | 2.7311 | -0.0044 |
| minutes_l10_lt10 | 1,503 | 2.0236 | 2.0419 | -0.0184 |
| regular_season | 15,132 | 2.5224 | 2.5394 | -0.0170 |
| rested | 12,507 | 2.5066 | 2.5261 | -0.0195 |
| rotation_minutes_l10 | 11,990 | 2.6017 | 2.6168 | -0.0152 |
| same_team_l10 | 14,305 | 2.5358 | 2.5506 | -0.0148 |
| team_changed_l10 | 827 | 2.2775 | 2.3375 | -0.0600 |

## AST (validation, n=15,132)

Training rows with a projection: 27,180 of 32,992. Strongest baseline by MAE `ast_rate_l10_x_pred_minutes_lgbm`, by RMSE `ast_linear_blend`; Step 8B selected `ast_rate_l10_x_minutes`.

| Model | MAE | RMSE | Bias |
|---|---|---|---|
| lightgbm_l1_no_minutes_projection | 1.3480 | 1.9003 | -0.3053 |
| lightgbm_l1_full | 1.3488 | 1.9023 | -0.3176 |
| lightgbm_l1_no_opponent | 1.3496 | 1.9126 | -0.3313 |
| lightgbm_l2_full | 1.3808 | 1.8669 | -0.0126 |
| lightgbm_l2_no_minutes_projection | 1.3815 | 1.8690 | -0.0125 |
| ast_rate_l10_x_pred_minutes_lgbm | 1.3830 | 1.8878 | -0.0208 |
| ast_rate_l10_x_pred_minutes_blend | 1.3830 | 1.8849 | -0.0445 |
| ast_rate_l10_x_minutes | 1.3841 | 1.8926 | -0.0410 |
| lightgbm_l2_no_opponent | 1.3856 | 1.8737 | -0.0056 |
| ast_linear_blend | 1.3877 | 1.8806 | -0.0218 |
| ast_l10 | 1.3892 | 1.8988 | -0.0404 |
| ast_l5 | 1.4265 | 1.9491 | -0.0306 |
| ast_rate_l5_x_minutes | 1.4265 | 1.9491 | -0.0306 |
| ast_rate_l5_x_pred_minutes_blend | 1.4275 | 1.9418 | -0.0337 |
| ast_rate_l5_x_pred_minutes_lgbm | 1.4279 | 1.9458 | -0.0101 |
| ast_l3 | 1.4808 | 2.0319 | -0.0259 |
| ast_rate_l3_x_minutes | 1.4810 | 2.0286 | -0.0293 |
| ast_rate_l3_x_pred_minutes_blend | 1.4813 | 2.0205 | -0.0317 |
| ast_rate_l3_x_pred_minutes_lgbm | 1.4814 | 2.0254 | -0.0081 |

| Comparison (Δ = first − second) | Δ MAE [95% CI] | Δ RMSE [95% CI] |
|---|---|---|
| L1 full − strongest MAE `ast_rate_l10_x_pred_minutes_lgbm` | -0.0342 [-0.0407, -0.0271] | +0.0145 [+0.0050, +0.0241] |
| L1 full − strongest RMSE `ast_linear_blend` | -0.0389 [-0.0456, -0.0324] | +0.0217 [+0.0144, +0.0291] |
| L1 full − 8B selected | -0.0353 [-0.0422, -0.0281] | +0.0097 [-0.0001, +0.0193] |
| L1 full − L1 without minutes projection | +0.0008 [-0.0019, +0.0034] | +0.0020 [-0.0009, +0.0050] |
| L1 full − L1 without opponent | -0.0008 [-0.0031, +0.0013] | -0.0103 [-0.0133, -0.0076] |
| L2 full − strongest MAE `ast_rate_l10_x_pred_minutes_lgbm` | -0.0022 [-0.0079, +0.0033] | -0.0210 [-0.0289, -0.0127] |
| L2 full − strongest RMSE `ast_linear_blend` | -0.0069 [-0.0112, -0.0022] | -0.0137 [-0.0199, -0.0080] |
| L2 full − 8B selected | -0.0032 [-0.0095, +0.0028] | -0.0257 [-0.0344, -0.0170] |
| L2 full − L2 without minutes projection | -0.0007 [-0.0027, +0.0013] | -0.0021 [-0.0044, +0.0004] |
| L2 full − L2 without opponent | -0.0048 [-0.0074, -0.0023] | -0.0068 [-0.0109, -0.0031] |
| L1 full − L2 full | -0.0321 [-0.0385, -0.0256] | +0.0354 [+0.0296, +0.0418] |

L1 full, top features by gain: ast_rate_l10_x_pred_minutes 0.550, ast_l10_mean 0.244, ast_rate_l5_x_pred_minutes 0.071, ast_l5_mean 0.022, minutes_l3_mean 0.021, pred_minutes_lgbm 0.017, pred_minutes_blend 0.012, minutes_l5_mean 0.008

L2 full, top features by gain: ast_rate_l10_x_pred_minutes 0.529, ast_l10_mean 0.321, ast_rate_l5_x_pred_minutes 0.051, ast_l5_mean 0.037, ast_l3_mean 0.009, opp_allowed_ast_l10 0.007, minutes_l3_mean 0.006, opp_allowed_pts_l10 0.006

L1 full vs `ast_rate_l10_x_pred_minutes_lgbm` by subgroup (MAE)

| Subgroup | n | L1 | Baseline | Δ |
|---|---|---|---|---|
| away | 7,518 | 1.3379 | 1.3774 | -0.0395 |
| back_to_back | 2,625 | 1.3685 | 1.3971 | -0.0287 |
| home | 7,614 | 1.3596 | 1.3885 | -0.0290 |
| later_season | 15,132 | 1.3488 | 1.3830 | -0.0342 |
| low_minutes_l10 | 3,142 | 0.8762 | 0.9185 | -0.0423 |
| minutes_l10_10_20 | 4,071 | 1.0750 | 1.1042 | -0.0292 |
| minutes_l10_20_30 | 6,275 | 1.4159 | 1.4540 | -0.0381 |
| minutes_l10_30_plus | 3,283 | 1.8187 | 1.8443 | -0.0256 |
| minutes_l10_lt10 | 1,503 | 0.7836 | 0.8341 | -0.0505 |
| regular_season | 15,132 | 1.3488 | 1.3830 | -0.0342 |
| rested | 12,507 | 1.3446 | 1.3801 | -0.0354 |
| rotation_minutes_l10 | 11,990 | 1.4726 | 1.5047 | -0.0321 |
| same_team_l10 | 14,305 | 1.3609 | 1.3942 | -0.0332 |
| team_changed_l10 | 827 | 1.1386 | 1.1900 | -0.0513 |

L2 full vs `ast_linear_blend` by subgroup (RMSE)

| Subgroup | n | L2 | Baseline | Δ |
|---|---|---|---|---|
| away | 7,518 | 1.8560 | 1.8710 | -0.0150 |
| back_to_back | 2,625 | 1.8736 | 1.8889 | -0.0153 |
| home | 7,614 | 1.8776 | 1.8901 | -0.0125 |
| later_season | 15,132 | 1.8669 | 1.8806 | -0.0137 |
| low_minutes_l10 | 3,142 | 1.3112 | 1.3167 | -0.0055 |
| minutes_l10_10_20 | 4,071 | 1.4992 | 1.5117 | -0.0125 |
| minutes_l10_20_30 | 6,275 | 1.9208 | 1.9362 | -0.0153 |
| minutes_l10_30_plus | 3,283 | 2.3529 | 2.3693 | -0.0165 |
| minutes_l10_lt10 | 1,503 | 1.2270 | 1.2265 | +0.0004 |
| regular_season | 15,132 | 1.8669 | 1.8806 | -0.0137 |
| rested | 12,507 | 1.8655 | 1.8789 | -0.0134 |
| rotation_minutes_l10 | 11,990 | 1.9870 | 2.0023 | -0.0153 |
| same_team_l10 | 14,305 | 1.8814 | 1.8951 | -0.0138 |
| team_changed_l10 | 827 | 1.5957 | 1.6085 | -0.0128 |

## Artifact SHA-256

| File | SHA-256 |
|---|---|
| ast/feature_importance.json | `672edf9f1967122765b85ba9b788fd8a2b288ef5d642f86bd467663726cbd051` |
| ast/metrics.json | `4b7ce8ac272184fe7ff017bc4fe33c5b22b66961db517317ab336b20eaeaa75f` |
| ast/model_l1_full.txt | `abe64ad5ce53dcb04df9a99e9bda3fefa68f164d0e5b6369aa823267bb0ec9a0` |
| ast/model_l1_no_minutes_projection.txt | `eaaab76420ae9ff9ce64f764e46485a2190c2c9d82e90e473e97cf877d3bda60` |
| ast/model_l1_no_opponent.txt | `ec7ca430029ea3028d96ab59b88ba2b8e182bceff27b69117194b6f7a5d621fa` |
| ast/model_l2_full.txt | `52bea7e48f387ee164e0008eecd5cf13e334897e51155766d2d17fb700a4755e` |
| ast/model_l2_no_minutes_projection.txt | `4b251acb349c93ed53641e3929f7bd8fb0306593b05a19a6d2a2bff35f7fe47e` |
| ast/model_l2_no_opponent.txt | `674804e645ebd1fb009e8d5c42818ba800ab05517bc5de36d24043d495611147` |
| ast/tuning.json | `914eda5c8556d8ad769b9c979b184753078d7a6897ca86bf59f7694b14b33f30` |
| config.json | `748a0ee0e10d1a02d7afe58fd85821c3b7e322c0c2114bee0eb829828a9b2682` |
| feature_schema.json | `245f67da0abf978e5a5a0ac4183915c96376b11c0a86cab94628c96f3b85a199` |
| minutes_projection.json | `08c9de84bb53cd6c036522c9e3038db44febd918b2de3b10a4dc89ea075a2f58` |
| pts/feature_importance.json | `4dded6555d0944be85c2fa3cb97aebfa6143053d15429c848e09237bba90bc1f` |
| pts/metrics.json | `528e248fe85b8671f322735430f67b9fa75d5114999ad125f573f1baa8683d46` |
| pts/model_l1_full.txt | `80426ebff3495854654a79adf4907ad00bd2710ceba43049b85c94ead6063aa6` |
| pts/model_l1_no_minutes_projection.txt | `7a055853ef0877b26023691fc413a67726573da23f8c73e470146fa629cf4d9e` |
| pts/model_l1_no_opponent.txt | `432a1c08a65d8058fcfe0ae161b0bf8ca0b8db8fd5655f580d15e58021132a72` |
| pts/model_l2_full.txt | `cbcec550d4e431964884921a8e09a2dd0fd05c38ca072e015fc7f2342aaf70cd` |
| pts/model_l2_no_minutes_projection.txt | `76e4296026b27cda8ff1a643f91cad6c172422f44860889e0a4cc43fc281b861` |
| pts/model_l2_no_opponent.txt | `0b3d3324653fba5723b7f5f77fa4f415d4e3c0bc1b2bb18d6f013700852a7e1c` |
| pts/tuning.json | `51d0a4f596852b1e51de25e10585673262415d3707d814e63f5246b62eab2d1e` |
| reb/feature_importance.json | `85dc0f2ded3a7f0aacd8222857ab1c2c04556b38649ea5bcfbb801f29b1e91a4` |
| reb/metrics.json | `492355a15a97fd144404e5c6891f982cddd7641bd6c0584bd7449c65aefbc248` |
| reb/model_l1_full.txt | `50dd4abe1fead14291e4a5fdcbcba75e27a6d64d3d05aa5081422b46c9304b04` |
| reb/model_l1_no_minutes_projection.txt | `5848666eec3741240abdce23ec810b2aec0f401fe42074f676bae20729fd9e51` |
| reb/model_l1_no_opponent.txt | `5d5278146aaf9824bddb1929be516d73479a821b67d9f78d37ac6ace687bd006` |
| reb/model_l2_full.txt | `1ceb2f0353a443aa55d6805f551ad594885559bd89585291ea1dca049cdb84da` |
| reb/model_l2_no_minutes_projection.txt | `6a4b7e25527b34d26ec6451d912ac4f3ec030c3487eb1c362356a2883c1d32ee` |
| reb/model_l2_no_opponent.txt | `1b830e6dad92cc7a86fa8db447e5aaa6d689c11035b8f46ba169fff5e0ed8804` |
| reb/tuning.json | `09706dad631906875b6270552db114fb28f98df06e548f0d4b9f87c5123555e8` |
| split_manifest.json | `8adfd9a3c1df92a05e11ca1194fa3ad6c2fcb366b21c069e4674ab33403b5140` |
| warehouse.json | `6a54311dd3169dfeae7ce2db5e55bd03858052b422db46ff15791bce1dbabeeb` |
