# Phase 6: production readiness audit

Checked in the early hours of 2026-12-01 ET, from `main` at `0a67b9a` on
`fix/production-readiness`. A scheduled player-forecast publication (`4c4b0bc`,
05:42Z) arrived during the audit and was merged in; counts below that name the
player view (603 cards) are from the publication before it, which kept 17 games.
Only frontend defects were changed. No model, artifact, workflow or backend file
was modified.

**Verdict: PASS WITH WARNINGS**

## Findings

| # | Severity | Finding | Status |
|---|---|---|---|
| 1 | High | Published player history holds at most 10 games, not 20 | Open: publication; fix proposed |
| 2 | High | Data and logo permissions are unresolved or conflict with published terms (Phase 11D) | Open: owner decision |
| 3 | Medium | Player estimates are unvalidated; the saved game record shows the market ahead | Disclosed on the site; no change |
| 4 | Medium | Scheduled workflows run hours late | Open: workflow; fix proposed |
| 5 | Medium | A failed Forecast Lab run raises no alert | Open: workflow; fix proposed |
| 6 | Medium | Data publications deploy to production without CI or a deployment check | Open: workflow and settings; fix proposed |
| 7 | Medium | Started games could appear as upcoming while a page loaded | Fixed |
| 8 | Medium | Saved estimates for started games showed unasked when every game had started, and on profiles | Fixed |
| 9 | Medium | Today's projection preview ignored the selected date | Fixed |
| 10 | Low | Large blank space under the homepage games beside a tall Trending Players column | Fixed |
| 11 | Low | The phone More menu kept an Information heading | Fixed |
| 12 | Low | Near-even games can show the win favourite behind on projected score | Open: model output; fix proposed |
| 13 | Low | Photo credits are missing on `today-props` surfaces (no photo is published today) | Open: required before any approval |
| 14 | Low | The longest gap between forecast publications exceeded the 36-hour staleness limit once | Open: follows from 4 |
| 15 | Low | The warehouse is one release asset overwritten each run | Open: fix proposed |
| 16 | Low | Older audit scripts no longer match the site | Open: update or retire |
| 17 | Low | Unknown game ids and player providers answer 200 with the not-found view | Open: known since Phase 11C |
| 18 | Low | Lighthouse finds no meta description on player pages (rendered per request) | Open |
| 19 | Low | A page loaded as a publication deploys can request script files that are gone | Open: hosting limit |

The verdict means no defect found here stops the site being used. It does not
clear finding 2, which Phase 11D recommended resolving before release, and
finding 1 is a stated requirement that is not yet met.

## Data reliability

### Player history (finding 1)

- `player_history.json`, generated 2026-11-30 2:03 PM ET: `window_max` 10; 503
  players, 4,196 rows. 357 have 10 rows; none has more. 339 players have played
  more than 10 games and 64 have played 20 or more.
- Cause: that file was written by the previous publisher. The 20-game publisher
  reached `main` at 4:38 PM ET the same day. Later runs that day were skipped by
  the gate, which asks only whether today's files exist, not which window they
  hold.
- Expected: the first daily run on or after 04:00 ET on 2026-12-01 publishes up
  to 20. The 20-game publisher was verified in Phase 11D on a scratch copy; it
  was not rerun here. Not yet verified in production.
- Proposed, needing approval: dispatch Daily Forecast manually, or wait for the
  scheduled run and check `window_max` is 20. Longer term, have
  `daily_published.py` treat a smaller `window_max` than the publisher's as not
  published.

### Consistency of published files

| Check | Result |
|---|---|
| History rows: duplicates, order, counts, flags, nulls, negatives | none wrong |
| History rows present in the results archive with the same tip-off | all 4,196 |
| Standings and "record so far" against 296 game results | 30 of 30 agree |
| Season projections: title, playoff and top-seed totals | 1.0002, 16.000, 2.000 |
| Records plus games left | 22 teams 82; 8 teams 81 (Cup knockout games not yet scheduled) |
| Game forecasts: 930 games; duplicates, already played, probability, score and total arithmetic | none wrong |
| Saved game record: 296 games; saved before tip-off, matched to results and the append-only log | all |
| Player snapshots: 18 files, 98 games; seals and timing flags | all verify; no game issued twice |
| Finals since the first snapshot with a saved pregame player estimate | 91 of 91 |
| Current player view against its snapshot | identical |
| Duplicate players (history, roster, view) | none |
| History players no longer on a roster; rostered players without history | 7; 35 |
| Quarter scores that do not add to the final | 14, all overtime games; the page adds an overtime column |

Near-even games (finding 12): in 34 of 930 forecasts the side above 50% to win
is behind on projected margin, by under 0.5 points and with the probability
within 1.4 points of even. None tips off in the next 48 hours. Both figures come
from the published forecast. Proposed: decide in the model code how the two
should agree; the frontend does not adjust either.

### Displayed figures against the files

Recomputed independently and compared with the rendered pages of the local build.

| Surface | Compared | Mismatches |
|---|---|---|
| Player trends | 1,071 rows on 503 profiles | 0 |
| Game-history summaries | 503 profiles | 0 |
| Player directory | 538 rows | 0 |
| Trending Players | population, counts and listed ids | 0 |
| Projected standings | 30 rows | 0 |
| Team season performance | 30 teams | 0 |
| Awards watchlist | 5 entries, order | 0 |
| Completed games: saved game prediction | 60 pages | 0 |
| Completed games: saved player estimates and results | 19 pages; 1,872 estimates, 1,215 results | 0 |
| Predictions: player cards | 603 | 0 |
| Predictions: game rows | 80 | 0 |

Current standings come from ESPN at request time. At the check, 12 teams were one
game ahead of the archive: games of 2026-11-30 not yet ingested.

### Pregame and reconstruction

Completed pages show only a saved record that predates tip-off and matches the
result. A game with no saved player estimate says none is rebuilt. The model
replay stays in a closed disclosure titled "After-the-game reconstruction",
labelled Backtest.

## Model validation, as measured

Player models, Step 8D.1 (one-shot frozen test, 2026-11-08): **INCONCLUSIVE**.

- Against the earlier baselines the models had lower error (conditional on
  playing, MAE: minutes 5.23 vs 5.61, points 4.61 vs 4.85, rebounds 1.92 vs
  1.96, assists 1.33 vs 1.36) and better participation log loss (0.345 vs 0.362).
- One required condition failed: the decile gap exceeded 10% for points (10.9%)
  and rebounds (10.2%).
- Limits stated by the report: historical, box-score-conditional rows on
  backfilled data; not a blind holdout; not evidence of live pregame readiness.
- No error figure was computed for the saved live estimates in this audit, to
  avoid spending the prospective evaluation outside its protocol.

Game model, walk-forward benchmark dated 2026-10-26: Brier 0.2141 against the
market's 0.2069 on 14,643 priced games (difference 0.0072, 95% interval 0.0059 to
0.0086); accuracy 65.7% against 67.6%. The weekly benchmark is disabled.

Game model, saved record this season (296 games): Brier 0.2322 against 0.2009;
accuracy 61.5% against 67.6%; difference 0.0312, interval 0.0179 to 0.0444;
margin error 11.9 points. It scores the **earliest** saved forecast for each
game, made a median 85 days ahead, so it does not measure the forecast shown the
day of a game.

## Publication workflows

Runs examined: Daily Forecast 55, Slate Refresh 56, Forecast Lab 61. One failure
(a manual Forecast Lab run, 2026-11-17, at its commit step). No open or closed
failure issue. No day since 2026-11-02 lacks a forecast publication. The one day
without a player-history commit, 2026-11-27, followed a day without games.

- **Skipped runs** are the gate working: once today's files exist, later triggers
  stop before any request. It is also why finding 1 persisted.
- **Lateness (4).** Slate Refresh scheduled runs started a median of at least 4.7
  hours after their slot. The first forecast publication of a day landed at a
  median 1:00 PM ET (8:12 AM to 10:12 PM). Early games can tip off before the
  day's refresh. Proposed: an external scheduler that calls `workflow_dispatch`.
- **Alerts (5).** Daily Forecast and Slate Refresh open an issue on failure;
  Forecast Lab does not, and its push has no retry. Proposed: the same failure
  step, and a pull-rebase-push retry.
- **No gate on data (6).** Commits pushed with the workflow token start no CI
  run, Vercel has no deployment check, and branch protection is unavailable on
  this plan. Proposed: validate artifacts inside the publishing job (parse them
  with the frontend readers) before pushing.
- **36 hours (14).** Longest gap between forecast commits since 2026-11-02: 36.4
  hours. The pages warn in that case.
- **Warehouse (15).** `warehouse-latest` is replaced in place. Proposed: keep a
  few dated assets.
- **Recovery.** A failed ingest keeps the last artifacts; publishers refuse to
  shrink them; manual dispatch is the documented recovery.

Finding 19: one live Lighthouse run overlapped a deployment (05:44Z) and logged
404s for two script files. Every page checked afterwards referenced files that
exist. A reload resolves it; the plan offers no version skew protection.

## Frontend changes

- Before the browser reads the clock, games read "Checking status" and count only
  under All Games; Predictions and the preview list nothing and say they are
  checking tip-off times. Without JavaScript those lists stay in that state.
- Predictions hides started games until asked, including when all have started.
  Linking to one game, or choosing the after-tip-off view, counts as asking. A
  profile keeps a started game's saved estimates closed until opened.
- Game pages and score cards still show their labelled pre-game figures for a
  started game: opening that game is the request, and the card figure is part of
  the schedule. Left unchanged.
- The projection preview follows the selected date and sits directly under the
  games, in their column from 1024px: the gap fell from 391px to 32px. Below
  that width the order is unchanged, with Trending Players between the two.
- The More menu lists How It Works under a divider.

## Photos: sourcing and approval

- Nothing is published: the registry is empty and every surface shows initials.
- Source: `discover_headshots discover` finds Wikimedia Commons files matched
  through Wikidata's ESPN player id. It downloads nothing. ESPN images are not
  used; availability on a CDN is not permission.
- Waiting: 10 players, one candidate each; 4 eligible (CC BY), 6 needing licence
  review (share-alike or restricted). 538 players are listed.
- To publish a photo: `copyright_review`, `likeness_review` and `approval` each
  `approved` with a named reviewer and date; accepted licence terms for
  share-alike; `display_contexts` chosen; then `install-approved`. A copyright
  licence does not cover the athlete's likeness.
- Contexts: `team-roster`, `game-roster`, `player-profile`, `mvp-watchlist`,
  `today-props`, `award-watchlist`. None names Predictions.
- Finding 13: profiles and rosters show the licence credit; Today's preview,
  Trending Players and the directory (`today-props`) do not. Add the credit there
  before approving that context.

## Pages and performance

### Coverage

| Check | Result |
|---|---|
| Every page of the local build: 8 sections, 30 teams, 538 players, 930 unplayed and 296 finished games | 1,802 answered 200; slowest 0.3s |
| Internal links on those pages | 15,312 distinct; none broken, none to a removed or deferred page; 730 section anchors present |
| Layout, one `h1`, axe (WCAG 2.0–2.2 A/AA and best practice), console, at 320, 375, 768, 1024 and 1280px | 18 pages per width, all 30 teams at 320 and 1280: no overflow or violation. Only console error: Vercel's analytics script, absent outside Vercel |
| Charts, search, filters, trending and standings toggles, URL history, at 375 and 1280px | 30 of 30 checks at each width |
| Navigation, More menu, back navigation, cold-landing parent links | Passed |
| Empty states: no search result, empty date, no estimate, unknown player, unknown page | Present |

### Cold-load transfer at 390px, local build, five seconds after load (KB)

| Page | Total | Scripts | Document | Images | Third party |
|---|---:|---:|---:|---:|---:|
| Today | 444 | 187 | 39 | 180 | 208 |
| Games | 461 | 191 | 36 | 187 | 215 |
| Players | 315 | 174 | 72 | 1 | 58 |
| Predictions, players | 262 | 196 | 56 | 1 | 0 |
| Predictions, games | 448 | 196 | 56 | 187 | 187 |
| Teams | 393 | 170 | 18 | 187 | 187 |
| Season Projections | 286 | 175 | 46 | 55 | 54 |
| How It Works | 181 | 164 | 8 | 1 | 0 |
| Team | 269 | 183 | 17 | 36 | 50 |
| Player | 202 | 171 | 21 | 1 | 0 |
| Game, unplayed | 287 | 185 | 33 | 16 | 58 |
| Game, final | 247 | 185 | 39 | 14 | 13 |

### Lighthouse 13.6.0, one run per page, headless Chromium

The two columns are different servers (Vercel and this machine), so they are not
a before-and-after comparison. Best practices: 100 live, 96 locally (the missing
analytics script).

| Page | Mobile score, LCP (live before / local after) | Desktop score (live / local) | Accessibility | KB |
|---|---|---|---|---:|
| `/` | 89, 3.6s / 95, 2.7s | 100 / 100 | 100 | 349 |
| `/games` | 88, 3.6s / 94, 3.0s | 98 / 100 | 100 | 409 |
| `/players` | 91, 3.2s / 96, 2.7s | 100 / 100 | 100 | 321 |
| `/forecast` | 96, 2.2s / 95, 3.0s | 100 / 100 | 100 | 268 |
| `/forecast?view=games` | 97, 2.2s / 94, 3.0s | 100 / 100 | 100 | 437 |
| `/season` | 96, 2.3s / 97, 2.6s | 100 / 100 | 100 | 391 |
| `/projections` | 96, 2.7s / 95, 2.9s | 100 / 100 | 100 | 292 |
| `/how-it-works` | 98, 1.7s / 98, 2.4s | 100 / 100 | 100 | 187 |
| `/teams/SA` | 93, 3.2s / 96, 2.9s | 100 / 100 | 100 | 255 |
| `/players/espn/1966` | 100, 1.0s / 98, 2.4s | 99 / 100 | 100 | 203 |
| `/games/401910068` | 98, 2.4s / 96, 2.7s | 100 / 100 | 100 | 229 |
| `/games/401909328` | 95, 2.5s / 96, 2.7s | 99 / 100 | 100 | 251 |

SEO: 100, except player pages 91 (finding 18) and game pages 63 (excluded from
search by `robots.txt` and `noindex`, as configured).

## Tests

| Check | Result |
|---|---|
| Frontend tests | 94 suites, 1,185 passed |
| Backend tests (Python 3.12.13) | 1,822 passed, 1 deprecation warning |
| Lint, typecheck, `git diff --check` | Clean |
| Production build | 109 static pages |
| `player_profile_audit.mjs`, isolated fixture build | Passed at four widths |
| `shooting_context_audit.mjs` | Fails an assertion, identically on the live site before this change |
| `slate_audit.mjs`, `team_schedule_audit.mjs` | Fail identically on the live site before this change |
| `home_slate_audit.mjs`, `static_background_audit.mjs` | Fail: expect a heading removed in an earlier release |
| `courtside_audit.mjs` | Fails: its browser is not installed here and its `/lab` page no longer exists |
| `game_comparison_audit.mjs`, `theme_journey_audit.mjs`, `hydration_risk_audit.mjs` | Not run: each needs its own fixture or historical builds; unchanged since before the consumer redesign |
| `shoot.mjs`, `generate-icons.mjs` | Not audits |

## Not tested

Safari, Firefox, screen readers, physical devices, real browser zoom and
OS text settings, and a live game night. Lighthouse and timings are laboratory
figures from one machine.
