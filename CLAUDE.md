# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this app is

**CourtGeek** is an NBA research and forecasting dashboard: a Next.js 15 frontend that reads published JSON, a Python backend that builds a SQLite warehouse from ESPN and publishes forecasts and observations, and GitHub Actions that refresh it daily. Deployed on Vercel.

Supported features:

- **Game forecasts** — win probability, expected margin and total, scored against the closing line.
- **Season and playoff projections** — record, seed distribution, play-in, playoff and title odds, and the projected bracket.
- **Observed research** — live standings, team pages and rosters, player game logs (the last 20 completed games, shown on the profile as the last 10 or 20 and averaged in the directory), the last three meetings against each opponent, and the MVP watchlist (ESPN's dated expert picks with observed stats).
- **Player model research** — LightGBM participation, minutes and PTS/REB/AST models with frozen artifacts under `backend/data/research/`.

## Standing rules

- **The market is the benchmark.** Accuracy claims are paired Brier/log-loss against the closing line on named games, or they are not made.
- **Calibration gates the product.** Displayed confidence never exceeds measured confidence.
- **Baselines are never deleted**, and a regression blocks promotion.
- **No fabricated data.** Missing stays missing; NULL never becomes 0.
- **The frontend never computes a probability.** It renders published artifacts.
- **Observed and predicted stay separate.** Nothing on the game-forecast path reads the player tables (`test_courtgeek_schema.py::TestModelIsolation`).
- **Frozen research artifacts and forecast quarantine records are never edited by hand.**
- **Suspect the harness first** when a challenger beats the closing line.

## Known landmines

- **ESPN `dates=` filters on US Eastern date, not UTC.** Range fetches overlap and de-duplicate on event id.
- **Train/serve skew.** `FeatureBuilder.vector_for` is the serving path; never serve a feature it cannot populate.
- **Apply the offseason regression (`regress_to_season`) when projecting**, never in a backtest.
- **ESPN files the All-Star Game and the NBA Cup Championship as regular season.** Franchises are filtered by participation, not name; the Cup final does not count in standings.
- **Refuse bracket placeholders ("TBD") at the ingester.** A postponed game's original event is neither a result nor a fixture.
- **`pickcenter` mixes sportsbook prices with model forecasts.** Only prices are the market; backfilled lines are not closing lines. Shin is the default de-vig.
- **`games` is results only**; unplayed games live in `scheduled_games`.
- **Elo requires ordered input.** `iter_games` orders on `(date_utc, game_id)` and consumers raise on disorder.
- **Season rollover is July.**
- **Player participation:** a DNP is asserted only on `didNotPlay`; `active` and `reason` are not evidence. A "0"-minute, all-zero line counts as played only if a play names the player. Audited retractions live in `player_ingest.RETRACTIONS`.
- **ESPN host is `site.web.api.espn.com`, never `site.api`.**
- **Vercel fails on ESLint warnings.** Run `npx next lint` before pushing.

## Architecture

### Backend (`backend/`)

- `services/data/` — warehouse (SQLite, gitignored, released as `warehouse-latest`), ESPN loader, player box-score parser (`player_box.py`), transactional player ingest (`player_ingest.py`), player-history read contract.
- `services/espn/` — rate-limited ESPN client.
- `services/ratings/`, `prediction/`, `simulation/`, `playoffs/`, `forecast/` — Elo, margin model and market maths, Monte Carlo season simulation, best-of-seven enumeration, model versioning.
- `services/research/` — player models, pregame snapshots, prospective protocol and warehouse release helpers.
- `scripts/` — entry points, run as `python3 -m backend.scripts.<name>`.
- `data/` — committed artifacts: `predictions/`, `history/`, `courtgeek/` (player history, matchups, roster index, MVP watchlist, props) and `research/`.

### Frontend (`src/`)

Next.js 15 App Router. Pages read artifacts from disk through `src/lib/`; live standings and scores come from ESPN at request time. Dark-only CourtGeek charcoal-and-mint design: CSS variables, never Tailwind colours; brand colour on chrome only; flat backgrounds only. See `docs/DESIGN.md`.

**Today and Games** share `DailySlate` and `ScoreCard` (`StandingsPanel` is on Games only); game states come from `src/lib/gameStatus.ts`. Today carries no banner or sportsbook trending section. Trending Players (Today only) and the profile's trends and consistency come from `src/lib/playerTrends.ts`: descriptive, never a prediction or probability.

**Players.** The directory lists the published catalog (`src/lib/playerCatalog.ts`: roster index plus history, one row per ESPN id) with a slate-only view. **Comparison is deferred** (see below): its page `/players/compare?a=espn:<id>&b=espn:<id>` assembles both sides in `src/lib/playerComparison.ts` from the existing directory, trend and projection modules: add no second definition of a statistic there, and say so wherever samples, trend windows or projected games differ. No full-season averages or shooting efficiency: the history holds at most 20 appearances.

**Predictions and game pages.** `/forecast` (titled Predictions) separates player projections from game predictions. `/games/[id]` shows a state-adaptive scoreboard; a finished game compares only what was saved before tip-off: the game record in `live_record.json` when it matches the archived result, and player snapshots whose seal verifies (`src/lib/savedForecast.ts`). Never rebuild an estimate after a game; the `p_model` backtest stays labelled as an after-the-game reconstruction.

**Navigation** has one source, `src/components/shell/navigation.tsx`. Primary, with no heading: Today `/`, Games `/games`, Players `/players`, Predictions `/forecast`, Teams `/season` (also current on `/teams/[abbr]`). There is no League group. At the bottom of the sidebar, with no heading: How It Works `/how-it-works` (plain-language explainer; under a divider in the More sheet on phones). `/projections` was removed on 2026-12-01 and redirects permanently (308) to `/season` in `src/middleware.ts`. The `/standings` page was removed (2026-11-30); the standings sections on Games and team pages remain (removed from Today 2026-11-30). Phones show Today, Games, Players and Predictions as tabs and the rest under More. List only routes that exist. Playoffs, a historical archive and model performance have no page yet. `/players/compare` and `/predict` are deferred until after public testing: temporary redirects in `src/middleware.ts` (to `/players` and `/forecast?view=games`), no links anywhere, implementations preserved. Do not re-link them or build head-to-head publication maintenance without approval (`docs/deferred-features.md`). `/beta-forecast` redirects to `/forecast`.

Design language is **CourtGeek charcoal and mint** (owner-approved 2026-11-29, superseding charcoal-orange, teal and walnut). Flat canvas `#121212`, sidebar `#181818`, opaque panels `#1e1e1e`, selected surface `#262626`, borders `#333333`, ink `#f2f2f2`/`#a1a1a1`, brand mint `#7de3db`. Data accents are positive `#6fd08c`, stable `#e0b56c` and negative `#e16d70`; they are never the only cue. Panel radii stay within 6-10px, spacing is compact and cards cast no shadow. Brand colour is CHROME ONLY (wordmark, active nav, selected controls, focus ring, links) and never colours data: mint is close to the positive green. Colour on content carries meaning only. Sans for headings, prose, nav, controls and link or disclosure labels; monospace for numbers, timestamps, identifiers, code and compact data tags. **No animated or decorative backgrounds, gradients or atmosphere effects** (owner instructions 2026-10-12 and 2026-11-29). Preserve useful chart/bracket interactions, focus/hover feedback and loading indicators. See docs/DESIGN.md §2, §3 and §6a.

Teams (`/season`) shows observed record, projected chances and projected standings. The Season Projections page was folded into it on 2026-12-01: its team-strength rankings, projected-wins charts and awards views are no longer rendered, while the season-simulation calculations and artifacts are unchanged. Team performance (`src/lib/teamPerformance.ts`) and roster averages are descriptive arithmetic over published results. `matchups.json` figures include home-court advantage and each team's rest as of the build; its note (`MATCHUP_NOTE` in `build_history.py`) must keep saying so.

### Automation (`.github/workflows/`)

- `daily_forecast.yml` — restores the warehouse, refreshes results, publishes forecasts, player history, matchups, roster index and MVP watchlist in path-scoped commits, then republishes the warehouse.
- `slate_refresh.yml` — refreshes the daily slate.
- `weekly_benchmark.yml` — scheduled benchmarks.
- `ci.yml` — backend, research-model and frontend checks.

## Conventions

- Every probability renders as text; absent data renders as absent.
- Publishers refuse rather than replace a good artifact with a worse one, open the warehouse read-only, and skip timestamp-only rewrites.
- Backend tests use absolute imports (`from backend.services...`).
- `HARDWOOD_WAREHOUSE` points scripts at another warehouse file.

## Common commands

| Task | Command |
|---|---|
| Refresh the current season | `python3 -m backend.scripts.build_warehouse --current-season` |
| Integrity check | `python3 -m backend.scripts.validate_warehouse_integrity` |
| Publish the forecast | `python3 -m backend.scripts.forecast_season --sims 20000` |
| Score the live record | `python3 -m backend.scripts.score_live` |
| Backfill player box scores | `python3 -m backend.scripts.backfill_player_logs --current-season` |
| Publish player history | `python3 -m backend.scripts.build_player_history` |
| Publish opponent matchups | `python3 -m backend.scripts.build_player_matchups` |
| Publish the MVP watchlist | `python3 -m backend.scripts.build_mvp_watchlist` |
| Backend tests | `python3 -m pytest backend/tests/` |
| Frontend tests | `npm test` |
| Lint and typecheck | `npx next lint && npm run typecheck` |
| Dev server | `npm run dev` |

Phase 10 plain-language rules: no visible "Beta" anywhere (`/beta-forecast` still redirects; internal `beta-forecast-*` identifiers are kept). Profiles and comparisons never show 80% ranges. Trend labels are Trending Up, Trending Down and No Clear Trend, and the trend rule must not be changed without approval (see `docs/phase-11a-trend-evaluation.md`). Betting-market figures are research only and never shown as Edge or Kelly on consumer surfaces.

Publication facts verified in Phase 11A: player projections are issued only for games tipping off within 14 hours of a Forecast Lab run, so later games have none yet. `matchups.json` is only rebuilt by a full `build_history` run (the Weekly Benchmark, whose cron is still disabled); the daily job passes `--skip-matchups`, so it goes stale; the page that shows it is deferred. See `docs/deferred-features.md`, which also records the unresolved model fingerprint difference. The season simulation uses team ratings and home advantage, not the game model's full feature set; do not describe them as the same model.

Accessibility (Phase 11B): follow the accessibility rules in `docs/DESIGN.md` — field edges at 3:1, no opacity-faded text, names that start with the visible words, decorative team marks beside names, wrapping rather than truncating names, and focus clear of the phone bars. Real screen readers and devices have not been tested.

Performance (Phase 11C): content links pass `prefetch={false}` and navigation uses `IntentLink`, so a page does not download other pages unasked. Pages that send games to the browser pass `toSlateGames(...)`, not forecast rows. Browser standings reads time out after 12s and offer a retry. See `docs/phase-11c-report.md`.
