# Step 8C.3 LightGBM participation classifier — RESEARCH_ONLY, provisional

- Warehouse SQLite `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`
- Feature schema `ea4a69caa5c799311d292333cf787ec2bea5c3e9b69d983a75f067bf4b4a433b`
- Model `9d452a3a48f27158d28e40b890a4cf85f9d85b977f28ac1f0374ea0e83cff05f` (LightGBM 4.7.0, 166 rounds)
- Calibrator `3c59ccc9659fcdbdb57bb1a6bf3ddb1c85c25a2482cf10d02dd5ecbf38478845` (chosen on training data: **none**)
- Split matches Step 8B: True; 8B baselines reproduced: True; test set **not evaluated**

Values are the warehouse's current values, which can include ESPN corrections published after a game. observed_at is a local ingest clock and the 2024-25 and 2025-26 seasons were backfilled long after they were played, so the data cannot be replayed as known on the day. Corrections are rare (8 archived rows of 73,448) and touch only post-game box-score values.

## Population (conditional on the historical box score)

No pregame roster, injury report or inactive list is stored. Samples are box-score rows (8B eligibility). Rebuilt pregame candidate rule: A candidate for team T's game g was listed by T in one of T's last 10 games that had finished by g's cutoff (start + 4 h), and was with T at his most recent such listing. Only earlier box scores are read; the target game's box score only scores the audit.

| Split | Samples | Pregame candidates | Coverage | Played rate (candidate / box-score only) |
|---|---|---|---|---|
| train | 47,424 | 46,928 | 0.9895 | 0.8165 / 0.6371 |
| validation | 19,032 | 18,794 | 0.9875 | 0.8244 / 0.6555 |

Validation: 4,576 pregame candidates are absent from the target box score (traded, waived, inactive or unlisted); they have no label and are not in the population.

## Tuning (inner holdout from the training split)

| Leaves | Min leaf | Rounds | Log loss | Brier |
|---|---|---|---|---|
| 7 | 100 | 163 | 0.29960 | 0.09356 |
| 7 | 400 | 208 | 0.29924 | 0.09340 |
| 15 | 100 | 125 | 0.29910 | 0.09340 |
| 15 | 400 | 166 | 0.29866 | 0.09327 |
| 31 | 100 | 114 | 0.29917 | 0.09347 |
| 31 | 400 | 171 | 0.29870 | 0.09321 |

## Calibration choice (training only: fitted on earlier out-of-fold rows, scored on the inner holdout)

| Method | Log loss | Brier | ECE |
|---|---|---|---|
| none | 0.29753 | 0.09292 | 0.01363 |
| platt | 0.29829 | 0.09311 | 0.01756 |
| isotonic | 0.29842 | 0.09321 | 0.01314 |

## Validation (scored once; identical samples)

| Model | n | Brier | Log loss | ECE | AUC | Mean p |
|---|---|---|---|---|---|---|
| lightgbm_none | 19,032 | 0.10901 | 0.34830 | 0.01299 | 0.8389 | 0.8312 |
| lightgbm_platt | 19,032 | 0.10898 | 0.34804 | 0.01174 | 0.8389 | 0.8294 |
| lightgbm_isotonic | 19,032 | 0.10896 | 0.34816 | 0.01357 | 0.8389 | 0.8283 |
| train_rate | 19,032 | 0.14618 | 0.46809 | 0.00771 | 0.5000 | 0.8146 |
| frequency_l10 | 19,032 | 0.11626 | 0.37520 | 0.05268 | 0.8169 | 0.7696 |
| logistic | 19,032 | 0.11216 | 0.35818 | 0.02355 | 0.8327 | 0.8269 |

Observed played rate 0.8223.

## Differences (game-clustered bootstrap, 95% CI; negative favours the first model)

| Comparison | Brier | Log loss | ECE |
|---|---|---|---|
| lightgbm_none_vs_logistic | -0.00315 [-0.00392, -0.00233] | -0.00988 [-0.01208, -0.00750] | -0.01056 [-0.01612, -0.00424] |
| lightgbm_none_vs_frequency_l10 | -0.00725 [-0.00844, -0.00597] | -0.02690 [-0.03084, -0.02287] | -0.03969 [-0.04693, -0.02835] |
| lightgbm_none_vs_lightgbm_platt | +0.00004 [+0.00001, +0.00007] | +0.00026 [+0.00013, +0.00040] | +0.00125 [-0.00007, +0.00191] |
| lightgbm_none_vs_lightgbm_isotonic | +0.00005 [-0.00012, +0.00022] | +0.00014 [-0.00032, +0.00058] | -0.00058 [-0.00384, +0.00210] |

## Calibration bins (validation, lightgbm_none)

| Bin | n | Mean predicted | Observed |
|---|---|---|---|
| 0.1–0.2 | 73 | 0.1741 | 0.0959 |
| 0.2–0.3 | 193 | 0.2432 | 0.1813 |
| 0.3–0.4 | 393 | 0.3524 | 0.3588 |
| 0.4–0.5 | 1,073 | 0.4628 | 0.4753 |
| 0.5–0.6 | 1,474 | 0.5488 | 0.5645 |
| 0.6–0.7 | 1,374 | 0.6501 | 0.6114 |
| 0.7–0.8 | 1,363 | 0.7539 | 0.7447 |
| 0.8–0.9 | 2,422 | 0.8575 | 0.8452 |
| 0.9–1.0 | 10,667 | 0.9673 | 0.9584 |

## Subgroups (validation; lightgbm_none vs logistic)

| Group | n | Played | LGBM log loss | Logistic log loss | Δ | LGBM ECE | Logistic ECE | Reliable |
|---|---|---|---|---|---|---|---|---|
| away | 9,458 | 0.823 | 0.3486 | 0.3562 | -0.0076 | 0.0135 | 0.0189 | yes |
| back_to_back | 3,262 | 0.827 | 0.3690 | 0.3813 | -0.0123 | 0.0229 | 0.0369 | yes |
| box_score_only | 238 | 0.655 | 0.6368 | 0.6617 | -0.0248 | 0.0958 | 0.1296 | yes |
| dnp_l10_1_3 | 5,593 | 0.799 | 0.4678 | 0.4798 | -0.0119 | 0.0188 | 0.0555 | yes |
| dnp_l10_4_plus | 3,944 | 0.519 | 0.6507 | 0.6731 | -0.0224 | 0.0238 | 0.0521 | yes |
| dnp_l10_none | 9,495 | 0.962 | 0.1523 | 0.1558 | -0.0035 | 0.0064 | 0.0172 | yes |
| home | 9,574 | 0.821 | 0.3480 | 0.3601 | -0.0121 | 0.0150 | 0.0282 | yes |
| later_season | 19,032 | 0.822 | 0.3483 | 0.3582 | -0.0099 | 0.0130 | 0.0235 | yes |
| listed_l10_5_9 | 188 | 0.697 | 0.5067 | 0.5591 | -0.0524 | 0.0654 | 0.1214 | no |
| listed_l10_full | 18,685 | 0.824 | 0.3462 | 0.3555 | -0.0093 | 0.0127 | 0.0226 | yes |
| listed_l10_lt5 | 159 | 0.736 | 0.4054 | 0.4300 | -0.0246 | 0.0578 | 0.0717 | no |
| low_minutes_l10 | 5,483 | 0.624 | 0.5882 | 0.6056 | -0.0174 | 0.0212 | 0.0504 | yes |
| no_prior_appearance | 35 | 0.371 | 0.6641 | 0.7023 | -0.0382 | 0.1067 | 0.1297 | no |
| pregame_candidate | 18,794 | 0.824 | 0.3447 | 0.3543 | -0.0097 | 0.0127 | 0.0230 | yes |
| regular_season | 19,032 | 0.822 | 0.3483 | 0.3582 | -0.0099 | 0.0130 | 0.0235 | yes |
| rested | 15,770 | 0.821 | 0.3440 | 0.3534 | -0.0094 | 0.0109 | 0.0267 | yes |
| rotation_minutes_l10 | 13,514 | 0.904 | 0.2502 | 0.2569 | -0.0067 | 0.0158 | 0.0143 | yes |
| same_team_l10 | 17,698 | 0.834 | 0.3359 | 0.3448 | -0.0089 | 0.0128 | 0.0226 | yes |
| team_changed_l10 | 1,334 | 0.668 | 0.5131 | 0.5361 | -0.0230 | 0.0207 | 0.0536 | yes |

## Feature importance (gain)

| Feature | Gain share | Splits |
|---|---|---|
| dnp_last_10_team_games | 0.677 | 409 |
| minutes_l3_mean | 0.198 | 522 |
| minutes_l5_mean | 0.048 | 188 |
| rest_days | 0.025 | 414 |
| minutes_l10_mean | 0.021 | 248 |
| games_with_team | 0.013 | 253 |
| pts_l10_mean | 0.010 | 171 |
| season_type | 0.004 | 66 |
| appearances_l10 | 0.001 | 21 |
| appearances_l3 | 0.001 | 8 |
| listed_last_10 | 0.000 | 3 |
| is_home | 0.000 | 15 |
| team_changed_l10 | 0.000 | 5 |
| appearances_l5 | 0.000 | 1 |

## Artifact SHA-256

| File | SHA-256 |
|---|---|
| calibration.json | `59b8f4f4f5613c983a5565ff50e98c7fcffe8b7fd5194ee24952660da1e994ea` |
| calibrator.json | `3c59ccc9659fcdbdb57bb1a6bf3ddb1c85c25a2482cf10d02dd5ecbf38478845` |
| config.json | `149591d54b891ee9e8b6c460ab6a2fe6c82b2e2b5b489d644aa79410af37f892` |
| feature_importance.json | `87dad196151d7d564989f70df1908d2d9a3528b7808c8e9cd0b77f29224f3da9` |
| feature_schema.json | `ea4a69caa5c799311d292333cf787ec2bea5c3e9b69d983a75f067bf4b4a433b` |
| metrics.json | `33b64c4e92f2a870a0a1f81bf389fd06bb1374b49de00613f6d667ffcf29db98` |
| model.txt | `9d452a3a48f27158d28e40b890a4cf85f9d85b977f28ac1f0374ea0e83cff05f` |
| population_audit.json | `1b168522e34c994e72c10fbef88adb93fbb3f80361bf0ef1ccb7dbc547b32563` |
| predictions_validation.csv.gz | `71966f8a7bfb6dd14262b10dc79f5e5c238146c7b62e8c0714a28ce76efafcb6` |
| split_manifest.json | `9863138070b20557e4d6a8f96e136ca1d7c08b6f86aa075bbbcb9884c0cbecc3` |
| tuning.json | `56797996ba4e4207a7800a74aaa3f791d04a969cfa4a65e38cd0666c871f3d99` |
| warehouse.json | `6a54311dd3169dfeae7ce2db5e55bd03858052b422db46ff15791bce1dbabeeb` |
