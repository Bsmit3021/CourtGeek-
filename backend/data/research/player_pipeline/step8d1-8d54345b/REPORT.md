# Step 8D.1 one-shot frozen-test evaluation — RESEARCH_ONLY

**Verdict (mechanical, protocol step8d-protocol-2): INCONCLUSIVE**

- Protocol `6bc92675a97c3ae936998e4dea3ad26324dd4a10b558c672a290511c8a7272b4`; warehouse `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`
- Started 2026-11-08T18:44:03.373074+00:00; scored once; no test predictions written

> Not a perfectly blind holdout. Step 8B previously computed test metrics once for its selected baselines and stored their test predictions. In Step 8D.0 two test results were accidentally seen: one 8B test row (label and logistic probability) and the 8B rebounds baseline test MAE (about 1.96). No 8C LightGBM model was scored, tuned or selected on the test split before this run. This is a prespecified, one-shot challenger comparison of frozen models.

> Historical, box-score-conditional evaluation: rows are players listed in each test box score (as in 8B/8C), on backfilled data. It does not measure live pregame readiness: no roster, injury or inactive snapshot exists for the test dates, and absent pregame candidates are not scored.

## Participation (n=5,210)

| Model | Log loss | Brier | ECE | AUC |
|---|---|---|---|---|
| lightgbm | 0.34490 | 0.11033 | 0.0140 | 0.8482 |
| step8b_logistic | 0.36211 | 0.11440 | 0.0314 | 0.8304 |

LightGBM − 8B: log loss -0.01720 [-0.02193, -0.01232], Brier -0.00407 [-0.00585, -0.00223], ECE -0.0174 [-0.0268, -0.0024]

## Unconditional expectations (P(play) × conditional; DNP = 0)

| Stat | n | RMSE LGBM | RMSE 8B | ΔRMSE [95% CI] | ΔMAE [95% CI] | Bias LGBM / 8B | State |
|---|---|---|---|---|---|---|---|
| minutes | 4,792 | 7.8407 | 8.3334 | -0.4927 [-0.5673, -0.4216] | -0.3640 [-0.4307, -0.2951] | +0.199 / +0.321 | better |
| pts | 4,792 | 5.8089 | 5.9334 | -0.1246 [-0.1627, -0.0852] | -0.1340 [-0.1681, -0.0993] | +0.291 / +0.633 | better |
| reb | 4,792 | 2.4715 | 2.5632 | -0.0917 [-0.1147, -0.0692] | -0.0431 [-0.0602, -0.0268] | +0.038 / +0.098 | better |
| ast | 4,792 | 1.7197 | 1.7693 | -0.0496 [-0.0684, -0.0328] | -0.0183 [-0.0308, -0.0062] | +0.069 / +0.126 | better |

## Conditional on playing (separate population)

| Stat | n | MAE LGBM / 8B | RMSE LGBM / 8B | ΔRMSE [95% CI] | ΔMAE [95% CI] |
|---|---|---|---|---|---|
| minutes | 3,975 | 5.2284 / 5.6062 | 6.8568 / 7.3513 | -0.4945 [-0.5737, -0.4209] | -0.3778 [-0.4455, -0.3125] |
| pts | 3,975 | 4.6072 / 4.8460 | 5.9754 / 6.2088 | -0.2334 [-0.2852, -0.1849] | -0.2387 [-0.2830, -0.1956] |
| reb | 3,975 | 1.9173 / 1.9617 | 2.5280 / 2.6184 | -0.0903 [-0.1192, -0.0614] | -0.0444 [-0.0649, -0.0243] |
| ast | 3,975 | 1.3286 / 1.3590 | 1.7998 / 1.8575 | -0.0577 [-0.0789, -0.0377] | -0.0304 [-0.0459, -0.0158] |

## Decision rules

| NO-GO condition | Triggered |
|---|---|
| pre_scoring_gate_failed | False |
| any_primary_endpoint_worse | False |
| participation_log_loss_not_better | False |

| GO condition | Met |
|---|---|
| every_gate_passed | True |
| participation_log_loss_better | True |
| no_primary_endpoint_worse | True |
| at_least_3_of_4_rmse_better | True |
| participation_ece_le_0_03 | True |
| decile_gap_le_10pct_every_stat | False |
| no_reliable_subgroup_over_5pct | True |

Participation ECE 0.0140; decile gap ratios minutes 0.041, pts 0.109, reb 0.102, ast 0.082; reliable subgroups over +5% RMSE: {'minutes': {}, 'pts': {}, 'reb': {}, 'ast': {}}

## Populations

Test window {'first': '2026-04-14T23:30:00+00:00', 'last': '2026-11-07T03:00:00+00:00', 'games': 214}; exclusions: `{"participation": {"franchise_test_rows": 6033, "evaluated": 5210, "excluded_by_reason": {"feature_history_gap": 760, "feature_window_unusable": 3, "no_earlier_listing": 60}}, "minutes": {"participation_rows": 5210, "excluded_window_by_reason": {"insufficient_history": 390}, "excluded_label_quality_by_reason": {"pending_correction": 2, "pending_correction+team_game_exception_open": 4, "team_game_exception_open": 22}, "evaluated": 4792}, "pts": {"participation_rows": 5210, "excluded_window_by_reason": {"insufficient_history": 390}, "excluded_label_quality_by_reason": {"pending_correction": 2, "pending_correction+team_game_exception_open": 4, "team_game_exception_open": 22}, "evaluated": 4792}, "reb": {"participation_rows": 5210, "excluded_window_by_reason": {"insufficient_history": 390}, "excluded_label_quality_by_reason": {"pending_correction": 2, "pending_correction+team_game_exception_open": 4, "team_game_exception_open": 22}, "evaluated": 4792}, "ast": {"participation_rows": 5210, "excluded_window_by_reason": {"insufficient_history": 390}, "excluded_label_quality_by_reason": {"pending_correction": 2, "pending_correction+team_game_exception_open": 4, "team_game_exception_open": 22}, "evaluated": 4792}}`

