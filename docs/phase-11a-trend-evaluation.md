# Phase 11A trend evaluation

> **Adopted 2026-11-30 (Phase 11A.1)** by owner approval: the candidate rule is now the
> production rule in `src/lib/playerTrends.ts`. "Current" and "candidate" below mean the
> rules as they stood during the evaluation. The production code compares exact integers,
> so it labels 5 of 63,984 historical samples that this script's floating-point arithmetic
> left unlabelled; each has |Δ| / SE exactly 2, which the rule includes. All other samples
> agree, as do the published-history counts.

Supersedes `phase-10-trend-evaluation.md`, which used only each player's latest 20
games. Its summary that the candidate cuts false alarms "roughly in half to
sevenfold" was wrong: the reduction is about 4 to 7 times.

## Rules
Sample: a player's latest `n` completed appearances this season, 10 ≤ n ≤ 20, with every
value present. `k = floor(n/2)`; `R` = last k games, `P` = the k before them;
`Δ = mean(R) − mean(P)`. Threshold `T`: 2.0 PTS, 1.0 REB, 1.0 AST.

- **Current (in production code):** Up if Δ ≥ T, Down if Δ ≤ −T, otherwise No Clear Trend.
- **Candidate (not adopted):** as above, and also `|Δ| / SE ≥ 2` where
  `SE = sqrt((var(R) + var(P)) / k)`, sample variances with n−1. If SE = 0 the current
  rule decides.

## Method
Data: `courtgeek_player_games` from a read-only copy of the 2026-11-29 warehouse; played
games only; seasons 2025, 2026 and 2027 to date (all season types, one season per
sample). As-of dates: every Monday at 06:00 ET; players need 10 appearances and one in
the previous 14 days. 21,328 player-dates per statistic (67 dates). **Shuffled** = the
same sample in 20 random orders, so every label is chance. Player-dates overlap heavily
and are not independent, so no confidence intervals are claimed. The warehouse's
retraction filtering is not applied. Python results on the published history match the
TypeScript implementation's earlier counts.

## Eligible players
| Season | Players ever eligible | Dates | Eligible per date (median, range) |
|---|---|---|---|
| 2025 | 509 | 33 | 382 (26–427) |
| 2026 | 507 | 31 | 395 (55–435) |
| 2027 to date | 326 | 3 | 280 (122–326) |

## Share labelled Up or Down: actual / shuffled (%)
| Slice | PTS current | PTS candidate | REB current | REB candidate | AST current | AST candidate |
|---|---|---|---|---|---|---|
| All | 49.7 / 42.3 | 12.0 / 6.0 | 42.0 / 35.6 | 10.9 / 6.0 | 26.2 / 20.3 | 9.3 / 4.9 |
| 2025 | 49.0 / 42.0 | 11.9 / 5.9 | 41.8 / 35.4 | 11.2 / 6.0 | 25.6 / 19.9 | 8.9 / 4.8 |
| 2026 | 49.8 / 41.9 | 12.2 / 6.1 | 41.7 / 35.1 | 10.6 / 6.0 | 26.2 / 19.8 | 9.6 / 4.9 |
| 2027 to date | 56.6 / 52.9 | 10.3 / 7.1 | 48.5 / 46.0 | 9.8 / 6.9 | 33.7 / 30.9 | 8.9 / 6.6 |
| Under 15 min | 36.7 / 26.8 | 12.4 / 5.4 | 36.2 / 27.0 | 12.5 / 5.5 | 13.5 / 8.6 | 6.6 / 3.0 |
| 15–28 min | 52.0 / 43.4 | 13.8 / 6.2 | 43.4 / 36.4 | 11.5 / 6.1 | 26.4 / 19.4 | 10.4 / 5.2 |
| 28+ min | 57.5 / 54.3 | 9.0 / 6.3 | 44.9 / 42.0 | 8.6 / 6.2 | 37.0 / 31.8 | 9.9 / 6.2 |
| Mostly starts | 55.9 / 51.3 | 10.2 / 6.3 | 45.5 / 41.9 | 9.4 / 6.3 | 34.0 / 28.2 | 10.2 / 5.9 |
| Mostly bench | 45.2 / 35.9 | 13.3 / 5.8 | 39.4 / 31.1 | 12.0 / 5.8 | 20.6 / 14.6 | 8.6 / 4.2 |
| n 10–13 | 52.5 / 48.0 | 9.2 / 7.1 | 46.3 / 44.3 | 9.5 / 7.1 | 32.3 / 27.1 | 8.7 / 5.9 |
| n 14–19 | 47.5 / 41.0 | 10.4 / 5.9 | 41.9 / 35.7 | 11.4 / 6.1 | 26.5 / 20.1 | 8.0 / 4.7 |
| n 20 | 49.6 / 41.8 | 12.7 / 5.9 | 41.3 / 34.4 | 11.0 / 5.8 | 25.3 / 19.3 | 9.5 / 4.8 |

By calendar month the candidate ranged 7.6–18.4% actual against 3.4–7.3% shuffled. The
gap was smallest in each November.

## Does a label carry forward? Next 5 games above the sample average (%)
| Season, stat | Current: Up / None / Down | Candidate: Up / None / Down |
|---|---|---|
| 2025 PTS | 51.2 / 51.6 / 42.1 | 61.0 / 49.1 / 38.9 |
| 2025 REB | 50.5 / 48.1 / 40.5 | 62.2 / 46.6 / 38.2 |
| 2025 AST | 51.0 / 47.6 / 38.6 | 54.5 / 47.0 / 36.5 |
| 2026 PTS | 54.8 / 46.9 / 41.5 | 66.3 / 46.7 / 39.8 |
| 2026 REB | 49.3 / 48.6 / 41.5 | 59.7 / 47.0 / 38.3 |
| 2026 AST | 50.1 / 47.3 / 35.8 | 56.7 / 46.1 / 37.5 |
| 2027 PTS | 46.2 / 58.8 / 57.6 | 33.3 / 55.8 / 57.1 (n = 21 / 294 / 14) |

2027 rebounds and assists are similarly mixed on 11–25 labelled cases. In **every** group
(season, statistic, label and rule) the recent-window average predicted the next five
games **worse** than the whole-sample average (higher mean absolute error).

## Trending Players coverage (top 5 per direction)
Historical slates use a roster proxy (played for a slate team in the previous 30 days).

| | Lists full (5) current / candidate | Lists empty current / candidate |
|---|---|---|
| 2025 (197 days) | 88–96% / 64–71% | 0–2% / 5–6% |
| 2026 (193 days) | 89–98% / 66–74% | 0–0.3% / 2–4% |
| 2027 (21 days) | 91–95% / 50–64% | 0–2% / 5–10% |

Published history on 2026-11-30 (351 eligible): current Up/Down PTS 104/68, REB 85/77,
AST 67/37; candidate PTS 27/14, REB 16/16, AST 19/8. On the Nov 30 slate (160 eligible)
the candidate gives PTS 7/9, REB 4/6, AST 10/5, so each list can still be filled or nearly
filled.

## Conclusions
1. Most current-rule labels are what chance produces: the share above the shuffled
   rate is only about 2–10 points.
2. The candidate is more selective, and about half of its labels would still be expected by
   chance. Its direction carried forward more often than the current rule's in 2025 and
   2026. It has **not** been shown to do so in 2027 (three dates, small counts).
3. The candidate was proposed after looking at 2027 data; 2025 and 2026 are the closer
   thing to an out-of-sample check, but nothing here was pre-registered.
4. Neither rule is a forecast. "No Clear Trend" must not be read as proof of stability,
   and an Up or Down label is not proof of a real change.
