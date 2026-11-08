# Step 8B player baselines — RESEARCH_ONLY, provisional

Warehouse SQLite `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`. Values are the warehouse's current values, which can include ESPN corrections published after a game. observed_at is a local ingest clock and the 2024-25 and 2025-26 seasons were backfilled long after they were played, so the data cannot be replayed as known on the day. Corrections are rare (8 archived rows of 73,448) and touch only post-game box-score values.

## Splits

| Split | Samples | Games | First | Last |
|---|---|---|---|---|
| train | 48,080 | 1,818 | 2024-10-22 23:30:00+00:00 | 2026-01-01 01:00:00+00:00 |
| validation | 19,084 | 729 | 2026-01-03 00:00:00+00:00 | 2026-04-13 00:30:00+00:00 |
| test | 6,033 | 219 | 2026-04-14 23:30:00+00:00 | 2026-11-07 03:00:00+00:00 |

| Target | Train | Validation | Test |
|---|---|---|---|
| participation | 47,424 | 19,032 | 5,210 |
| minutes | 32,992 | 15,132 | 3,975 |
| pts | 32,992 | 15,132 | 3,975 |
| reb | 32,992 | 15,132 | 3,975 |
| ast | 32,992 | 15,132 | 3,975 |

## Participation (validation)

| Baseline | Brier | Log loss | ECE |
|---|---|---|---|
| train_rate | 0.1462 | 0.4681 | 0.0077 |
| frequency_l10 | 0.1163 | 0.3752 | 0.0527 |
| logistic **selected** | 0.1122 | 0.3582 | 0.0235 |

## minutes (validation)

| Baseline | MAE | RMSE | Bias |
|---|---|---|---|
| minutes_l3 | 5.1495 | 6.7854 | -0.1258 |
| minutes_l5 **selected** | 5.0694 | 6.6691 | -0.1391 |
| minutes_l10 | 5.1334 | 6.7313 | -0.1438 |

## pts (validation)

| Baseline | MAE | RMSE | Bias |
|---|---|---|---|
| pts_l3 | 4.9955 | 6.5613 | -0.1091 |
| pts_l5 | 4.8196 | 6.3182 | -0.1262 |
| pts_l10 **selected** | 4.6838 | 6.1359 | -0.1616 |
| pts_rate_l3_x_minutes | 4.9686 | 6.5209 | -0.1417 |
| pts_rate_l5_x_minutes | 4.8196 | 6.3182 | -0.1262 |
| pts_rate_l10_x_minutes | 4.6851 | 6.1380 | -0.1552 |

## reb (validation)

| Baseline | MAE | RMSE | Bias |
|---|---|---|---|
| reb_l3 | 2.0750 | 2.7585 | -0.0313 |
| reb_l5 | 1.9884 | 2.6392 | -0.0329 |
| reb_l10 | 1.9390 | 2.5640 | -0.0272 |
| reb_rate_l3_x_minutes | 2.0653 | 2.7417 | -0.0356 |
| reb_rate_l5_x_minutes | 1.9884 | 2.6392 | -0.0329 |
| reb_rate_l10_x_minutes **selected** | 1.9380 | 2.5669 | -0.0232 |

## ast (validation)

| Baseline | MAE | RMSE | Bias |
|---|---|---|---|
| ast_l3 | 1.4808 | 2.0319 | -0.0259 |
| ast_l5 | 1.4265 | 1.9491 | -0.0306 |
| ast_l10 | 1.3892 | 1.8988 | -0.0404 |
| ast_rate_l3_x_minutes | 1.4810 | 2.0286 | -0.0293 |
| ast_rate_l5_x_minutes | 1.4265 | 1.9491 | -0.0306 |
| ast_rate_l10_x_minutes **selected** | 1.3841 | 1.8926 | -0.0410 |

## Frozen test set (selected baselines only)

| Target | Baseline | n | Metrics |
|---|---|---|---|
| participation | logistic | 5,210 | Brier 0.1146, log loss 0.3631, ECE 0.0318 |
| minutes | minutes_l5 | 3,975 | MAE 5.6062, RMSE 7.3513, bias 0.7977 |
| pts | pts_l10 | 3,975 | MAE 4.8460, RMSE 6.2088, bias 1.0443 |
| reb | reb_rate_l10_x_minutes | 3,975 | MAE 1.9617, RMSE 2.6184, bias 0.1879 |
| ast | ast_rate_l10_x_minutes | 3,975 | MAE 1.3590, RMSE 1.8575, bias 0.1967 |
