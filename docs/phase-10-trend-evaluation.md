# Phase 10 trend evaluation (report only)

> Superseded by `phase-11a-trend-evaluation.md` (multi-season evaluation and a correction).

Question: does the current Trending Up / Trending Down rule separate real changes from
ordinary game-to-game variation? Method, not a replacement.

## Data and method
- `backend/data/courtgeek/player_history.json`: 351 players with at least 10 complete
  games (points, rebounds, assists).
- **Actual**: the current rule (`src/lib/playerTrends.ts`, `analyzeStat`) applied to each
  player's published games in their real order.
- **Shuffled**: the same games in 200 random orders per player. Shuffling removes any
  real trend, so every label is a false alarm by construction.
- **Variability-adjusted (candidate, not adopted)**: the same threshold, plus a
  requirement that the change is at least 2 standard errors (Welch-style, using the
  two windows' sample variances).

## Results (share of players labelled Up or Down)

| Rule | Stat | Actual | Shuffled (no trend) |
|---|---|---|---|
| Current | Points | 49.0% | 46.0% |
| Current | Rebounds | 46.2% | 38.9% |
| Current | Assists | 29.6% | 23.6% |
| Variability-adjusted | Points | 11.7% | 6.5% |
| Variability-adjusted | Rebounds | 9.1% | 6.2% |
| Variability-adjusted | Assists | 7.7% | 5.4% |

## Findings
1. The current rule labels about half of players as trending on points even when the
   games carry no order at all. Its actual labels are barely above its shuffled ones,
   so most current Trending labels describe ordinary variation.
2. The variability-adjusted candidate cuts the false-alarm rate roughly in half to
   sevenfold. It still labels about 5–6% of shuffled histories, because the test is
   repeated across windows and players.
3. Both rules compare only two windows of the last 20 games, so they ignore
   longer-term change.

## Recommendation
Do not switch rules without the owner's approval. Until then the UI labels describe
games already played and say that changes this size are often ordinary variation.
Treat the current labels as a **release blocker** for any claim that a player is
"trending": the wording is now honest, but the signal is weak.

Reproduce: `python3 trend_eval.py backend/data/courtgeek/player_history.json` (script kept
outside the repository, in the session scratchpad).
