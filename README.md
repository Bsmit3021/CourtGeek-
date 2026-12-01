# CourtGeek

**NBA research and forecasting dashboard.**

CourtGeek pairs calibrated NBA game and season forecasts, scored against the closing line, with observed research: live standings, team rosters and schedules, player game logs and head-to-head history, all labelled as observations rather than predictions.

## Features

- **Today** — the daily slate in Eastern time, live scores, Trending Players, the day’s players and a projection preview.
- **Games** — forecasts before tip-off; box scores, period scoring and recent meetings afterwards.
- **Teams and players** — rosters, schedules, last-20-game histories and the last three meetings against each opponent.
- **Projections** — season records, seeds, play-in, playoff and title odds, and the projected bracket.
- **Live record** — forecasts published before each tip-off, scored separately from the backtest.

## Quick start

```bash
# Backend
pip install -r requirements.txt
python3 -m backend.scripts.build_warehouse --seasons 2004-2027
python3 -m backend.scripts.validate_warehouse_integrity
python3 -m backend.scripts.forecast_season --sims 20000

# Frontend
npm install
npm run dev
```

The frontend reads published JSON artifacts, so a deploy doesn't depend on the Python process. GitHub Actions refreshes the artifacts daily.

## Layout

```
backend/
  services/   data, espn, ratings, prediction, simulation, playoffs, forecast, research
  scripts/    ingest, benchmark, publish and research entry points
  data/       committed artifacts (the warehouse is a release asset)
  tests/      backend regression tests
src/
  app/        Next.js App Router pages and API routes
  components/ UI components
  lib/        artifact readers, ESPN clients, formatters
```

See [CLAUDE.md](CLAUDE.md) for architecture, rules and known data pitfalls, and [docs/DESIGN.md](docs/DESIGN.md) for the design system.

## Testing

```bash
python3 -m pytest backend/tests/
npm test
npx next lint && npm run typecheck
npm run build
```

## Data source

All data comes from ESPN's public API. Sportsbook prices from ESPN's `pickcenter` block are stored separately from the public model forecasts in the same block, and only prices are used as the benchmark.

## Foundation and attribution

CourtGeek began as a fork of **Hardwood** ([`roni-altshuler/nba_predictor`](https://github.com/roni-altshuler/nba_predictor)), an open-source NBA forecasting project by Roni Altshuler, released under the MIT License. Hardwood supplies the forecasting engine, the warehouse and publishing pipeline. The original copyright and permission notices are retained, unchanged, in [LICENSE](LICENSE). Some internal identifiers, such as the `HARDWOOD_WAREHOUSE` environment variable, keep the Hardwood name for compatibility.

## Licence

MIT — see [LICENSE](LICENSE). Nothing here is betting advice.
