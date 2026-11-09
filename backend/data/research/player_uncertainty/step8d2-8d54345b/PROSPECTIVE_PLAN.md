# Step 8D.2 — Prospective validation plan (RESEARCH_ONLY, not yet started)

The frozen test split is spent. Any GO decision must come from games that have not been played when the plan is frozen.

## 1. Freeze before the first game
- Commit a protocol file (models, candidate intervals, recalibration maps, metrics, thresholds, stopping rule) and record its SHA-256.
- Reference: Step 8B pipeline. Challenger: the 8C LightGBM pipeline unchanged. Uncertainty candidates, separate from the challenger: `frozen_val_early_abs_conformal` (point ± conformal offset) and `lgbm_quantile_cqr_trainfold`.
- No refit, retune or recalibration during the window. A changed model starts a new window.

## 2. Timestamped pregame capture (a daily job, append-only, nothing published)
For each scheduled game, at a fixed lead time (e.g. T−90 min) and again at T−30 min, store:
- **Roster membership:** the team roster with ESPN athlete_id, as fetched at that time.
- **Injury report:** status per athlete_id (out, doubtful, questionable, probable), with the source and its fetch time.
- **Projected availability:** a participation probability computed only from the snapshot.
- **Feature snapshot:** every model input, serialized with a hash and computed from warehouse rows whose fetched_at is earlier than the capture time.
- **Predictions:** P(play), conditional and unconditional expectations, and intervals at 50/80/90%. Hash them and write them before tip-off; never modify them afterward.

The scored population is the pregame candidate list (roster minus players ruled out), not the box score. Players absent from the box score score as DNP. No postgame box-score data feeds a pregame field.

## 3. Outcomes and scoring
- **Labels:** box scores fetched after a settle delay of at least 24 hours, with ESPN corrections logged.
- **Point metrics:** primary endpoints as in protocol v2, with game-clustered bootstrap CIs.
- **Interval metrics:** coverage at 50/80/90 within ±3 points of nominal overall and in every reliable subgroup (n ≥ 200), plus mean width and interval score. Subgroups: home/away, back-to-back, low/rotation minutes, DNP history, team change, injury-report status, and playoffs vs regular season.
- **Calibration:** P(play) ECE ≤ 0.03, and the unconditional decile gap ≤ 10% of the mean for every stat.
- **Size:** at least about 6 weeks of regular season and at least 4,000 scored candidate rows, fixed in advance. One analysis at the end; no peeking-driven stops.

## 4. Gates before any public deployment
1. The capture job ran on at least 95% of games, and every prediction timestamp is earlier than tip-off.
2. The protocol's point decision is GO, interval coverage is within tolerance, and the calibration thresholds are met.
3. Licensing review of data sources (the D2 payloads and player_props are still pending).
4. Monitoring is in place: rolling coverage and ECE, with automatic withdrawal if 80% coverage stays outside 0.75 to 0.85 for two weeks.
