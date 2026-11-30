# Phase 11C: performance and regression

Baseline `fd4fa60`, measured and tested 2026-11-30. All figures are **laboratory
measurements** on one machine (production build, `next start`, headless Chromium
140). They are not real-user metrics: no field data (Core Web Vitals, INP,
device or network mix) has been collected.

## Transferred on a cold load

390px, real third parties, everything received in the five seconds after `load`,
in KB. Desktop differs only in the baseline, which prefetched more.

| Route | Before | After | Change |
|---|---:|---:|---:|
| Today | 1,756 | 416 | −76% |
| Games | 1,750 | 409 | −77% |
| Players | 451 | 311 | −31% |
| Player profile | 439 | 206 | −53% |
| Predictions | 402 | 251 | −38% |
| Teams | 2,153 | 393 | −82% |
| Team profile | 891 | 286 | −68% |
| Season Projections | 1,029 | 284 | −72% |
| Standings | 2,140 | 381 | −82% |
| How It Works | 395 | 182 | −54% |
| Game, upcoming | 608 | 230 | −62% |
| Game, final | 545 | 244 | −55% |

Where it came from:

- **Prefetching.** Every page downloaded other pages unasked: 109–256 KB
  compressed (1.0–2.2 MB decoded). Now 0 on load. Navigation links fetch on
  hover, keyboard focus or touch.
- **Team marks.** 500px files, about 55 KB each, drawn at 14–56px. Now 96px from
  ESPN's resizer: Today and Games 1,328 → 143 KB; Teams and Standings
  1,736 → 187 KB. This adds a dependency on `a.espncdn.com/combiner`; if it
  fails, the published address is used, then the team code.
- **Serialized games.** Client schedule views received full forecast rows.

| Page document | Raw before → after | Brotli before → after |
|---|---:|---:|
| Games | 822 → 513 KB | 36.8 → 24.1 KB |
| Today | 412 → 368 KB | 34.5 → 32.7 KB |
| Players | 814 → 815 KB | 36.5 → 36.6 KB |

First-load JavaScript from the build manifest grew by 0.1–2.0 KiB (gzip) per
route. JavaScript actually received fell, because prefetched route chunks are no
longer loaded.

A de-duplication of the Players directory was tried and removed: it cut raw size
by 79 KB but made the Brotli document 2.3 KB larger.

## Timing

390px, CPU slowed 4×, 150 ms round trip, 1.6 Mbps, cold cache, third parties
stubbed, median of 7 interleaved runs, milliseconds. Team marks are stubbed here,
so their saving does not show.

| Route | LCP | Hydrated | Blocking time | Main-thread time |
|---|---:|---:|---:|---:|
| Today | 860 → 844 | 1586 → 1587 | 50 → 48 | 701 → 582 |
| Games | 800 → 752 | 1667 → 1580 | 85 → 69 | 631 → 517 |
| Players | 804 → 812 | 1721 → 1722 | 80 → 80 | 601 → 503 |
| Predictions | 804 → 796 | 1643 → 1607 | 62 → 65 | 601 → 518 |
| Season Projections | 836 → 836 | 1614 → 1613 | 49 → 51 | 702 → 519 |
| Teams | 768 → 780 | 1488 → 1496 | 41 → 43 | 589 → 441 |
| Player profile | 872 → 860 | 1524 → 1512 | 51 → 55 | 524 → 378 |
| Game, final | 944 → 940 | 1580 → 1568 | 89 → 92 | 662 → 521 |

Paint, hydration and blocking time are unchanged within run-to-run noise, except
a small gain on Games. Main-thread time over the whole load fell 14–28%. One
click response was timed on Games (51 → 50 ms) and Players (4 → 4 ms).

## Inspected, not changed

- **Live scores:** one scoreboard read per page showing games; every 30 s only
  while a game is in progress. The response is 18 KB on the wire (238 KB decoded).
- **Standings:** one read per page, then every 5 minutes while visible, from a
  route cached for 300 s.
- **Player history:** 3.1 MB, 503 players, at most 20 rows each, no contract
  problems. The profile route re-reads and parses it on each request (about 7 ms
  of a 26–30 ms local response). The Players page serializes two bundled days.
- **Caching:** prerendered pages `s-maxage=31536000` per deployment; upcoming game
  pages revalidate after 6 hours; player profiles are rendered per request.
- **Deployment size:** largest traced function 33.5 MiB (Vercel limit 250 MB
  unzipped), middleware 34.1 kB, 110 prerendered pages, 22.4 MB of HTML and RSC.
  Sizes come from the local build; no deployment was made.
- **Saved snapshots:** 17 files (216 KB on disk, 2.0 MB inflated) are traced into
  the game route. All are read and verified once per server process (about 24 ms).
  Both grow through the season with no pruning.

## Regression

| Check | Result |
|---|---|
| Frontend tests | 92 suites, 1,168 passed |
| Backend tests | 1,822 passed, 1 pytest deprecation warning (Python 3.12.13) |
| Lint, typecheck, build, `git diff --check` | Clean; 110 pages |
| axe, WCAG 2.0–2.2 A/AA and best practice | 100 scans, 0 violations |
| Five widths, 320–1440px | 100 runs; no page overflow, unnamed control or heading error |
| Zoom (emulated), split, landscape, rail | 220 runs; no page overflow |
| Text at 200% and WCAG 1.4.12 spacing | 220 runs; one finding, below |
| Keyboard | 2,744 forward and 1,080 backward stops, none hidden once scrolled; no traps or missing focus rings |
| Interaction checks | 22 passed |
| Live, final, upcoming and failed scoreboard; standings hang and retry; intent prefetch; logo fallback | 32 passed (scoreboard and standings failures simulated) |
| Trends and consistency, recomputed independently | 1,452 rows on 503 profiles agree |
| Player estimates | 2,565 figures for 513 players agree; all shown as already tipped off |
| Saved predictions vs results | 94 final games, 2,608 player rows, 16,212 values agree (one `+0.0` is a published +0.008) |
| Routes | Retained pages 200, all 30 team pages 200, comparison and head-to-head 307, old beta route 308, removed routes 404 |
| Models, artifacts, workflows | `backend/` and `.github/` identical to `fd4fa60` |

## Remaining defects and limits

- Under added text spacing at 320–375px, the three-letter placeholder inside a
  team mark can clip while the image loads. The team is named beside it.
- With enlarged text, wide tables scroll sideways and long names can break inside
  a word in narrow columns.
- Some figure grids show a different number of columns than before at in-between
  widths (for example five MVP cards as four and one near 1024px).
- Player history bars are under 24px wide at 320–375px; Previous and Next buttons
  do the same job.
- Unknown game and player ids that stream a not-found view answer HTTP 200.
- 200% text was simulated by doubling the root font size. Text set in pixels does
  not grow that way; real browser zoom and OS text settings need a manual check.

## Release integrity

**Benchmark.** Dated 2026-10-26: 14,643 paired games, model error 0.2141 against
the market's 0.2069. The pages say the market was more accurate and that this is a
historical walk-forward. The weekly benchmark remains disabled. The saved game
record has 286 games; half were saved more than 84 days before tip-off, which the
Predictions page states. Player-estimate testing remains inconclusive.

**Publication compatibility.** Artifacts are unchanged and the build reads them.
At the last fetch `origin/main` (`d0c816a`) had no commit missing from this
branch. Publication jobs commit to `main`, so check again before merging. CI uses
Node 20; these checks ran on Node 22.

**Licensing and redistribution, unresolved (owner decision):**

| Material | Use | What is missing |
|---|---|---|
| ESPN scores, standings, box scores, rosters, injuries, history | Fetched live, committed to the repository, served by `/api/v1/*` | No licence or terms review recorded |
| ESPN-hosted team marks (NBA trademarks) | Hot-linked, now resized | No permission recorded |
| Sportsbook lines (The Odds API; ESPN prices) | Shown and stored | Redistribution terms not verified; README names only ESPN |
| MVP expert ranking | ESPN panel order and points reproduced with a link | No permission recorded |
| Athlete photos | None; initials only | Nothing, while the registry stays empty |
| Code | MIT fork of Hardwood | Notice retained |

## Manual checks not performed

Only headless Chromium was used. Safari is installed but was not driven, which
would need its Remote Automation security setting; Firefox and Xcode (and so the
iOS Simulator) are not installed. No screen reader or physical device was used.

- [ ] Safari (macOS and iOS): navigation, date and select controls, sticky bars, safe areas
- [ ] Firefox: layout, tables that scroll sideways, focus rings
- [ ] VoiceOver, NVDA, TalkBack: game cards, tables, standings retry, menu dialog
- [ ] Physical phones: touch targets, history chart, rotation
- [ ] Browser zoom to 200% and 400%; OS and browser text-size settings
- [ ] A real game night: live scores through to final
- [ ] A Vercel preview: function sizes, cold starts, ISR, response times
