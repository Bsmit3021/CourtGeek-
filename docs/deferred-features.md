# Deferred features

Owner decision, Phase 11A.2 (2026-11-30): dedicated player comparison and hypothetical
team head-to-head predictions wait until after public testing.

## What is off
| Route | Behaviour | Preserved implementation |
|---|---|---|
| `/players/compare` | temporary redirect (307) to `/players` | its page, `components/compare/`, `lib/playerComparison.ts`, `lib/compareParams.ts`, the `compare` prop of `PlayerProfileView` |
| `/predict` | temporary redirect (307) to `/forecast?view=games` | its page and `MatchupPicker`, `lib/matchupFreshness.ts`, `components/forecast/QuickPicks.tsx`, `build_matchups`, `matchups.json` |

Selections in old links are dropped. Tests for both implementations still run.
`playerComparison.ts`, `playerTrends.ts` and the shared statistics are unchanged.
Not affected: scheduled-game predictions, meeting history, opponent statistics, the
game page's box-score line comparison, trends, consistency and player projections.

`matchups.json` is still read by game pages, only to know which team codes have a team
page.

## To restore
1. Remove the route from `matcher` and `DEFERRED_REDIRECTS` in `src/middleware.ts`.
2. Comparison: add the Compare Players entry to `navigation.tsx` (with
   `excludes: ['/players/compare']` on Players) and pass `compare={compareHref(...)}`
   from the profile page.
3. Head to head: first resolve the two items below, then restore the links on Teams,
   team pages and game pages as they were at checkpoint `483c088`.
4. Update `removedPages`, `deferredRoutes`, `appShell`, `homeSlate` and `teamPage`
   tests, `DESIGN.md` and `CLAUDE.md`.

## Deferred: keeping head-to-head current (cancelled for now, nothing built)
`matchups.json` is written only by a full `build_history` run. The daily job passes
`--skip-matchups` and the Weekly Benchmark schedule is disabled, so the file falls behind
as ratings move. The committed file was rebuilt on 2026-11-30 from warehouse results
through 2026-11-28 and will go stale.

A possible approach when revisited (not approved): a `--matchups-only` flag that calls
the existing `build_matchups`, refuses unless there are 30 teams, 870 ordered pairs and
ratings equal to that run's `power_ratings.json`, plus one non-blocking daily step. No
workflow has been changed. Do not dispatch the Weekly Benchmark just for this: it
rebuilds every historical file and pushes to `main`.

## Deferred: model fingerprint investigation
Rebuilding on the verified 2026-11-29 warehouse on macOS refit the game model with the
served fitting code:

| Check | Local | Published |
|---|---|---|
| Training cut-off | 2026-11-29T01:30Z | same |
| Margin standard deviation | 12.647895522996414 | 12.647895522996418 |
| All 940 published game forecasts (`p_home`, margin, total) | reproduced exactly | |
| `artifact_sha256` | `9daf0d2a1720da79…` | `9028fe82aa866429…` |

The hash covers coefficients at full floating-point precision, so a difference in the
last digits between platforms or numeric libraries would explain it. **That is a
hypothesis, not a finding**: the published coefficients are not stored, so they were not
compared. To settle it, refit on the publishing platform (Linux, the workflow's Python
and NumPy versions) from the same warehouse and compare the hash, then the coefficient
arrays. If it differs there too, treat model provenance as unverified.
