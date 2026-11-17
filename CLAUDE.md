# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this app is

**CourtGeek** is an NBA research and forecasting dashboard: a Next.js 15 frontend that reads published JSON, a Python backend that builds a SQLite warehouse from ESPN and publishes forecasts and observations, and GitHub Actions that refresh it daily. Deployed on Vercel.

Supported features:

- **Game forecasts** — win probability, expected margin and total, scored against the closing line.
- **Season and playoff projections** — record, seed distribution, play-in, playoff and title odds, and the projected bracket.
- **Observed research** — live standings, team pages and rosters, player game logs (L3/L5/L10), the last three meetings against each opponent, and the MVP watchlist (ESPN's dated expert picks with observed stats).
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

Next.js 15 App Router. Pages read artifacts from disk through `src/lib/`; live standings and scores come from ESPN at request time. Dark-only CourtGeek teal design: CSS variables, never Tailwind colours; brand colour on chrome only; static backgrounds only. See `docs/DESIGN.md`.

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
