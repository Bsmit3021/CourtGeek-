# Step 8D.0 prediction-pipeline readiness — RESEARCH_ONLY, provisional

- Warehouse SQLite `8d54345b9e6fd677a6a92186b1bfaabe6c41ce9f9386feaf22d67a9fe2349baa`
- Protocol `6bc92675a97c3ae936998e4dea3ad26324dd4a10b558c672a290511c8a7272b4` (protocol.json, frozen before any test scoring)
- Test split: keys digested only; no features, predictions or labels read

## Gates

| Gate | Pass |
|---|---|
| integrity_checks_pass | yes |
| warehouse_sha_matches_all_steps | yes |
| test_keys_unchanged_across_steps | yes |
| no_lightgbm_step_evaluated_test | yes |
| frozen_models_reproduce_validation | yes |
| conditional_population_is_joint_played | yes |
| ci_research_job_requires_participation_tests | yes |
| protocol_frozen | yes |

All gates pass: **True**. Scope: independent evaluation of the box-score-conditional pipeline (as in 8B/8C). Not a pregame-roster deployment: no roster/injury snapshot exists for the test dates.

## Pregame sources

- Warehouse roster/injury/lineup tables: none
- Injury log: first observed 2026-08-17T15:55:26+00:00 (covers train/validation: False); names only, no athlete ids
- Roster index: one snapshot 2026-11-06T05:33:44Z (season 2027)
- Point in time: every pre-test player row and game row was fetched after the fact (backfill); no historical row is a point-in-time capture, so values may include later corrections

## Candidate reconciliation (rule from earlier box scores)

| Split | Labelled rows | Rule recall | Missed | Absent candidates (availability unknown) |
|---|---|---|---|---|
| train | 47,424 | 0.9895 | 496 | 11,890 |
| validation | 19,032 | 0.9875 | 238 | 4,576 |

**train** — missed rows by pregame reason: absent_from_team_last_10 278, first_listing_with_team 214, latest_listing_other_team 4

**train** — absent candidates by retrospective category: next_listed_by_other_team 1,306, not_listed_again_before_validation_end 1,271, returned_to_same_team 9,313

**train** — absent candidates by last pregame status: dnp_coach_decision 3,510, dnp_injury_or_illness 1,156, dnp_not_with_team 42, dnp_rest 5, dnp_suspension 16, played 7,161

**validation** — missed rows by pregame reason: absent_from_team_last_10 138, first_listing_with_team 100

**validation** — absent candidates by retrospective category: next_listed_by_other_team 251, not_listed_again_before_validation_end 983, returned_to_same_team 3,342

**validation** — absent candidates by last pregame status: dnp_coach_decision 972, dnp_injury_or_illness 581, dnp_not_with_team 42, dnp_rest 4, dnp_suspension 10, played 2,967

## Joint population (validation)

Participation rows 19,032; with a full valid L10 window 18,431; without: {'insufficient_history': 601}

| Stat | Joint rows | Played | DNP | Conditional pop = joint played |
|---|---|---|---|---|
| minutes | 18,289 | 15,132 | 3,157 | True |
| pts | 18,289 | 15,132 | 3,157 | True |
| reb | 18,289 | 15,132 | 3,157 | True |
| ast | 18,289 | 15,132 | 3,157 | True |

minutes: 142 ready rows excluded (15 of them DNP) by {'team_game_exception_open': 142}

pts: 142 ready rows excluded (15 of them DNP) by {'team_game_exception_open': 142}

reb: 142 ready rows excluded (15 of them DNP) by {'team_game_exception_open': 142}

ast: 142 ready rows excluded (15 of them DNP) by {'team_game_exception_open': 142}

## Validation dry run (no test data)

P(play) on the joint population (n=18,431): LightGBM log loss 0.34149, ECE 0.0130; 8B logistic 0.35040, ECE 0.0213; difference -0.00891 [-0.01106, -0.00654]

| Stat | Uncond. RMSE LightGBM | Uncond. RMSE 8B | ΔRMSE [95% CI] | ΔMAE [95% CI] | Cond. ΔRMSE [95% CI] |
|---|---|---|---|---|---|
| minutes | 8.2168 | 8.4019 | -0.1852 [-0.2117, -0.1583] | -0.1227 [-0.1451, -0.1006] | -0.2043 [-0.2333, -0.1754] |
| pts | 6.1656 | 6.2835 | -0.1179 [-0.1408, -0.0956] | -0.0169 [-0.0355, +0.0013] | -0.0928 [-0.1172, -0.0704] |
| reb | 2.5566 | 2.5933 | -0.0367 [-0.0451, -0.0286] | -0.0006 [-0.0076, +0.0063] | -0.0446 [-0.0540, -0.0353] |
| ast | 1.8355 | 1.8576 | -0.0222 [-0.0298, -0.0145] | +0.0086 [+0.0034, +0.0139] | -0.0257 [-0.0344, -0.0170] |

## Step 8D protocol (`step8d-protocol-2`, frozen before any test scoring)

One-shot independent evaluation of the frozen 8C pipeline against the frozen 8B pipeline on the frozen test split. Population is conditional on the historical box score (as in 8B/8C): no roster or injury snapshot exists for the test dates. It is not an evaluation of a live pregame deployment.

**Pre-scoring gates** (the test split is not read unless all hold):

- warehouse integrity checks pass; SQLite SHA-256 equals every upstream step
- test key digests equal 8B/8C.1/8C.2/8C.3 for every target
- each frozen model file matches its recorded SHA-256 and reproduces its stored validation predictions within 1e-6 in the same code path that will score the test split
- conditional population equals the joint played population on validation
- this protocol's SHA-256 is recorded in the output before the test split is read
- CI research job (LightGBM required) is green on the evaluated commit

**Primary endpoints**: participation log loss (participation population); unconditional RMSE: minutes, PTS, REB, AST (per-stat joint population). Uncertainty: paired bootstrap resampling whole games, 2000 reps, seed 8031, 95% percentile interval.

**Decision mechanics**: d = metric(LightGBM pipeline) - metric(8B pipeline); lower is better for every primary metric, so d < 0 favours LightGBM. Interval: 2.5th and 97.5th percentiles of d over the 2,000 game-level bootstrap draws (seed 8031); the point estimate is d on the full test population. better: upper bound < 0 (strictly); worse: lower bound > 0 (strictly); not_shown: the interval contains 0, including an endpoint exactly at 0. ECE, decile gap and subgroup checks use point estimates on the test population; subgroups with n < 200 are reported and ignored for the decision. Order: evaluate NO_GO first, then GO; anything that is neither is INCONCLUSIVE.

**GO** requires all of:

- every pre-scoring gate passed
- participation log loss is better
- no primary endpoint is worse
- at least 3 of the 4 unconditional RMSE endpoints are better
- participation ECE (10 equal-width bins) <= 0.03
- for every stat, max |mean predicted - mean observed| over prediction deciles of the LightGBM pipeline <= 0.10 x mean observed outcome
- no reliable subgroup where (LightGBM RMSE - 8B RMSE) / 8B RMSE > 0.05 for any stat

**NO-GO** if any of:

- any pre-scoring gate fails (the test split is then not scored)
- any primary endpoint is worse
- participation log loss is not better (worse or not_shown)

**Prior test exposure**: Step 8B computed test metrics once for its selected baselines (logistic, minutes_l5, pts_l10, reb/ast rate x minutes_l5) and stored test predictions with labels (predictions.csv.gz). Those numbers are fixed; 8B is not re-scored or re-selected. Accidental exposures in Step 8D.0: one test row of the 8B predictions file (its label and 8B logistic probability) was printed; the 8B REPORT.md line with the 8B rebounds baseline test metrics (MAE about 1.96) was printed. no 8C model was scored, tuned or selected on the test split. Nature: a prespecified, one-shot challenger comparison of frozen models; NOT a perfectly blind holdout, because 8B test results exist and two were seen.


**INCONCLUSIVE**: neither NO_GO nor GO: 8B stays the reference; the test split is still spent

**Rules**:

- the test split is scored once; no model, threshold, calibration or population change after it is read
- no model reselection, retuning, recalibration or refitting after the test evaluation, whatever the result
- a bug found after scoring is reported with both results; nothing is re-selected
- every metric is reported, including failures
- no sportsbook data as an input
- test predictions stay out of commits; nothing is published

## Files

| File | SHA-256 |
|---|---|
| artifacts.json | `aef647114b149db2ed7adb8d119d3f7ddfbeef3cec81b2b59684646dbaa0d510` |
| candidates.json | `b737d1df38959f5f189dc72a6db04f7b7deed3d9bf4bfdff52109d17580c2126` |
| compatibility.json | `e2800ef9f46ed31ff9c1bd988d3f6103bf21a2f817c718680e08a606435da896` |
| config.json | `62e80734102f8fc473485afa0f895a7dde9272dc2a83384ebdc0717089cf89f9` |
| dry_run.json | `18314bca16ba49f9039a4830d0a84432e51048a1636648ddc6bda18ebd642c7c` |
| missing_inputs.json | `9c53d78b9a6b8840cc0693943389820bce921af8daf26c2fd0012234bbbeeb54` |
| protocol.json | `6bc92675a97c3ae936998e4dea3ad26324dd4a10b558c672a290511c8a7272b4` |
| readiness.json | `6e937cc7f4b0974bb7b8cc4b0edeb1cbac485dc7db27081f64dfaea921b69995` |
| reproduction.json | `cc4659b0f97cf0140d764dfa2bca06bbd18777455c0b1aecbe229d3846de74d8` |
| sources.json | `bec4726e77f2fa76ced6091309b610ca8a398a66e1002d59bdfe2024631116cb` |
| warehouse.json | `6a54311dd3169dfeae7ce2db5e55bd03858052b422db46ff15791bce1dbabeeb` |
