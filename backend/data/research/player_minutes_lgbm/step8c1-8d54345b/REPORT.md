# Step 8C.1 LightGBM minutes challenger — RESEARCH_ONLY, provisional

- Warehouse SQLite `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`
- Feature schema `ea7c7d5150b2bea38a7f21f0a33ef2630373531017de95eb503560a1ee8ece84`
- Model `f3f7bfa4f95151ef52987cd076c934f9de2122b00886b817256fc959d496aa41` (LightGBM 4.7.0, 192 rounds)
- Split matches Step 8B: True; test set **not evaluated**

Values are the warehouse's current values, which can include ESPN corrections published after a game. observed_at is a local ingest clock and the 2024-25 and 2025-26 seasons were backfilled long after they were played, so the data cannot be replayed as known on the day. Corrections are rare (8 archived rows of 73,448) and touch only post-game box-score values.

## Tuning (inner holdout from the training split)

| Objective | Leaves | Min leaf | Rounds | MAE | RMSE |
|---|---|---|---|---|---|
| regression | 15 | 100 | 202 | 4.8685 | 6.2888 |
| regression | 15 | 400 | 129 | 4.8721 | 6.2811 |
| regression | 31 | 100 | 157 | 4.9113 | 6.3304 |
| regression | 31 | 400 | 151 | 4.8852 | 6.2954 |
| regression_l1 | 15 | 100 | 256 | 4.7898 | 6.2662 |
| regression_l1 | 15 | 400 | 192 | 4.7876 | 6.2650 |
| regression_l1 | 31 | 100 | 182 | 4.8102 | 6.2822 |
| regression_l1 | 31 | 400 | 165 | 4.8003 | 6.2728 |

Inner-holdout L5 baseline: MAE 4.9320.

## Validation (scored once)

| Model | n | MAE | RMSE | Bias |
|---|---|---|---|---|
| lightgbm | 15,132 | 4.9206 | 6.4648 | +0.0235 |
| minutes_l3 | 15,132 | 5.1495 | 6.7854 | -0.1258 |
| minutes_l5 | 15,132 | 5.0694 | 6.6691 | -0.1391 |
| minutes_l10 | 15,132 | 5.1334 | 6.7313 | -0.1438 |

LightGBM − L5, game-clustered bootstrap (2000 reps, 729 games): MAE -0.1488 [-0.1737, -0.1256], RMSE -0.2043 [-0.2333, -0.1754].

## Subgroups (validation)

| Group | n | LightGBM MAE | L5 MAE | Δ | Reliable |
|---|---|---|---|---|---|
| away | 7,518 | 4.9859 | 5.1442 | -0.1583 | yes |
| back_to_back | 2,625 | 5.2004 | 5.4237 | -0.2233 | yes |
| home | 7,614 | 4.8561 | 4.9955 | -0.1394 | yes |
| later_season | 15,132 | 4.9206 | 5.0694 | -0.1488 | yes |
| low_minutes_l10 | 3,142 | 5.8431 | 6.0174 | -0.1743 | yes |
| minutes_l10_10_20 | 4,071 | 5.6465 | 5.8264 | -0.1799 | yes |
| minutes_l10_20_30 | 6,275 | 4.6952 | 4.8164 | -0.1212 | yes |
| minutes_l10_30_plus | 3,283 | 4.1412 | 4.3042 | -0.1630 | yes |
| minutes_l10_lt10 | 1,503 | 5.5978 | 5.7466 | -0.1488 | yes |
| regular_season | 15,132 | 4.9206 | 5.0694 | -0.1488 | yes |
| rested | 12,507 | 4.8619 | 4.9950 | -0.1332 | yes |
| rotation_minutes_l10 | 11,990 | 4.6788 | 4.8210 | -0.1421 | yes |
| same_team_l10 | 14,305 | 4.8681 | 5.0131 | -0.1450 | yes |
| team_changed_l10 | 827 | 5.8291 | 6.0435 | -0.2144 | yes |

## Feature importance (gain)

| Feature | Gain share | Splits |
|---|---|---|
| minutes_l5_mean | 0.380 | 225 |
| minutes_l3_mean | 0.346 | 401 |
| minutes_l10_mean | 0.208 | 443 |
| pts_l10_mean | 0.029 | 214 |
| rest_days | 0.010 | 343 |
| pts_l3_mean | 0.005 | 120 |
| dnp_last_10_team_games | 0.004 | 130 |
| season_type | 0.003 | 96 |
| games_with_team | 0.003 | 151 |
| pts_l5_mean | 0.003 | 106 |
| ast_l10_mean | 0.002 | 86 |
| reb_l10_mean | 0.002 | 92 |
| ast_l5_mean | 0.001 | 62 |
| reb_l3_mean | 0.001 | 67 |
| reb_l5_mean | 0.001 | 56 |
| ast_l3_mean | 0.001 | 53 |
| is_home | 0.001 | 39 |
| team_changed_l10 | 0.000 | 4 |
| listed_last_10 | 0.000 | 0 |
