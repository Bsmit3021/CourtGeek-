# DESIGN.md — CourtGeek

A reusable design reference for this codebase: the tokens, the type, the
spacing, the components, and **the reasoning behind them**. Written in the
[getdesign.md](https://getdesign.md/) format so an agent picking up a new
page produces something that belongs here rather than a generic layout.

The visual language is **CourtGeek charcoal and mint**, approved by the owner
on 2026-11-29. It supersedes CourtGeek charcoal and orange (2026-11-18),
CourtGeek teal (2026-11-06) and the walnut Bugatti/Arena theme: a flat
charcoal-black dashboard, a restrained mint brand, opaque panels and compact,
nearly shadowless surfaces. Monospace numerics and colour ON DATA that only
ever carries meaning are unchanged. Dated QA notes in `docs/` describe the
theme of their own date.

---

## 1. The one-sentence brief

> A compact consumer analytics dashboard in charcoal and mint: direct and
> legible, where every number is monospaced and every colour on data means
> something.

If a change makes the page louder without making a number clearer, it is
wrong.

---

## 2. Colour

**CourtGeek charcoal and mint — owner-approved 2026-11-29.** The palette is
defined once in `src/app/globals.css`; components name tokens, never hexes.

### Canvas and surfaces

| Token | Value | Used for |
|---|---|---|
| `--background` | `#121212` | the flat page canvas |
| `--nav-bg`, `--sheet-bg` | `#181818` | sidebar, mobile bars, sheets |
| `--input-bg` | `#181818` | inputs |
| `--card-bg`, `--card-surface` | `#1e1e1e` | opaque panels; no card gradients |
| `--selected-bg`, `--card-hover`, `--background-tertiary` | `#262626` | selected controls, hover, tooltips |
| `--muted-bg` | `#2a2a2a` | bar tracks, inert fills |
| `--border-color`, `--nav-border` | `#333333` | hairlines and dividers |
| `--border-hover` | mint at 50% | hover only |
| `--skeleton-highlight` | white at 7% | the loading shimmer sweep |
| `--shadow-sm` | empty | cards sit flat |
| `--shadow-md/lg` | soft black | floating chrome only |

**No decorative depth.** There is no page atmosphere, background gradient, glow
or blur effect to add. Structure comes from the surface steps and hairlines.

### Shape

| Token | Value | Used for |
|---|---|---|
| `--radius-panel` | `10px` | large panels and sheets (Tailwind `rounded-lg`) |
| `--radius-card` | `8px` | `.card` |
| `--radius-inner` | `6px` | a card inside a card, date tiles (`rounded-md`) |
| `--radius-small` | `5px` | small elements, logo plates, tooltips (`rounded`, `rounded-sm`) |
| `--radius-pill` | `999px` | buttons, filters, inputs, nav items, status pills (`rounded-full`) |

### Ink

| Token | Value | Used for |
|---|---|---|
| `--text-primary` | `#f2f2f2` | headings, the number that matters |
| `--text-secondary` | `#a1a1a1` | body copy |
| `--text-tertiary` | `#a1a1a1` | captions, labels, absent values |

There are two ink levels. The tertiary name remains for existing components; a
dimmer third grey would fall under 4.5:1 on `#262626`. Hierarchy below primary
comes from size, weight and the eyebrow treatment.

### Selected controls and the former light surface

`.is-selected` is the selected state: `--selected-bg` fill, `--selected-border`
(mint at 50%, 3.63:1 on the fill) and `--selected-text` mint ink, 10.00:1. It
re-scopes nested ink to the same mint. A control styled with utility classes uses
the same three tokens. The mint hairline and ink carry the state, because the
fill alone is only a small step from the panel.

`.surface-light` and `.team-schedule` were a warm light surface. The class names
remain on components and now inherit the dark panel tokens.

### Brand

`--accent-brand` (`#7de3db`, soft `#a5ece6`, deep `#5bc4bc`) is **chrome
only**: the wordmark, active nav, selected controls, the focus ring, links and
disclosure labels. It never colours a probability, a result, a market line or a
chart series. It is 12.38:1 on the canvas and 11.02:1 on a panel. Keep it
restrained: no mint fills behind blocks of content and no mint rings on lists of
avatars.

This matters more than it did under orange. Mint and the positive green measure
only ΔE 10.8 apart in normal vision (below the 15 floor the validator uses for
telling two series apart), so a mint number would read as a favourable one.

`--accent-info` resolves to the brand mint, so links are chrome. The former pale
blue measured ΔE 6.6 from the mint. Inline links keep a visible underline.
`--accent-market` resolves to `--viz-market`, so market data cannot inherit the
brand.

### Data accents

| Token | Value | Means | On `#1e1e1e` |
|---|---|---|---|
| `--accent-primary` | `#6fd08c` | positive, favoured, model edge, playoff berth | 8.79:1 |
| `--accent-warn` | `#e0b56c` | stable, uncertainty, play-in, champion, backtest label | 8.73:1 |
| `--accent-loss` | `#e16d70` | negative, eliminated, a miss | 5.26:1 |

All three clear 4.5:1 on `#262626` (the lowest is negative at 4.77:1). Live text
uses `--live-text` `#e8888a`, 5.46:1 on `--live-bg`, where `#e16d70` itself is
only 4.35:1.

**These three are never the only cue.** As a set they fail the validator's
categorical separation: positive and stable are ΔE 4.8 under protanopia and 14.3
in normal vision. Every use carries a word, sign, letter or shape that says the
same thing. (The previous set had the same property, at ΔE 3.5 deutan.)

The root declares `color-scheme: dark` so native date/select controls inherit
the same theme on every page under either system preference. Wide evidence
tables use labeled focusable scroll regions for keyboard readers on phones.

**Colour carries meaning only, never decoration.** A hue that is not one of the
data accents or a chart token is not saying anything, and should be a neutral
grey.

### Chart colour is VALIDATED, not chosen

Chart series use their own tokens because a chart mark is a different job
from a link or a caption:

| Token | Value | Slot |
|---|---|---|
| `--viz-model` | `#5fa657` | categorical 1 — this model |
| `--viz-market` | `#3987e5` | categorical 2 — the closing line |
| `--viz-reference` | `#858585` | de-emphasis: baselines, the ideal diagonal |
| `--viz-grid` / `--viz-axis` | `#2a2a2a` / `#474747` | recessive gridlines and axes |
| `--viz-bar` | `#d9772b` | player and team stat bars |
| `--viz-bar-peak` | brand mint | the highest bar, or tied bars, in those graphs (`barColor`) |
| `--viz-seq-1..5` | `#24706a` → `#9ceae3` | sequential, one hue; reserved, no component reads it today |
| `--viz-cat-1..3` | `#5fa657`, `#3987e5`, `#c25ba6` | categorical, for team identity |
| `--viz-cat-field` | `#747474` | the aggregated tail, deliberately recessive (3.57:1) |

The series hexes are unchanged across theme changes. On 2026-11-29 the dataviz
skill's `validate_palette.js` was re-run against the panel `#1e1e1e`, because a
validation performed on a surface that no longer exists proves nothing:

```
validate_palette.js "#5fa657,#3987e5,#c25ba6" --mode dark --surface "#1e1e1e" --pairs all
  all checks pass; worst all-pairs ΔE 10.6 protan, 21.4 normal, 5.7 tritan
validate_palette.js "#24706a,#318e87,#45ada5,#66cdc5,#9ceae3" --ordinal --mode dark --surface "#1e1e1e"
  all checks pass; hue spread 1°, dark end 2.86:1
```

Re-run it before changing any series hex, and whenever the surface changes. Data
text colours are not chart marks: `--viz-model` stays `#5fa657` while
`--accent-primary` is a lighter step for small text.

Tritan separation for the categorical set is ΔE 5.7, which is only legal
**with secondary encoding**, so series are always direct-labelled as well as
coloured. That is a requirement, not styling.

**The categorical scale stops at three, and that is a measurement.** Re-run
with `--pairs all` — every line on a title-race chart is visible at once, so
checking only adjacent pairs misses the pair a reader actually confuses — the
trio above passes at worst ΔE 10.6 under CVD and 21.4 with normal vision.
Every four-hue set attempted failed:

| Pair | Worst ΔE | Why |
|---|---|---|
| green / orange | 4.6 deutan | the classic red-green confusion |
| blue / purple | 2.1 deutan, 13.1 normal | indistinguishable even with full colour vision |
| orange / red | 11.4 normal | too close in hue at a shared lightness |

So a fourth contender is never given a fourth hue. It folds into an explicit
"field" line — and because conference-title probabilities sum to one, three
named contenders plus the field is the entire distribution rather than a
truncation. Tritan separation for the trio is below the floor (5.7 in the 2026-11-29 run), so a team is ALWAYS
direct-labelled at its line's right edge, with the labels nudged
apart so two never land on one row.

Rules that do not bend:
- Sequential = one hue, light→dark. Diverging = two hues + a neutral grey
  midpoint. **Never a rainbow.**
- **One axis. Never a dual-axis chart.**
- Colour follows the entity, never its rank.
- Past ~4 series, fold the tail into a de-emphasised band (see
  `RatingHistoryChart`) or an explicit aggregate (see `TitleRaceChart`)
  rather than generating more hues.

---

## 3. Type

Two families, and the split is functional:

| Family | Variable | Used for |
|---|---|---|
| Native sans stack | `--font-sans` / `--font-display` | headings, prose, nav, buttons, controls, link and disclosure labels, table headers |
| Native monospace stack | `--font-mono-numeric` | **every number**, timestamps, identifiers, code, compact data tags |

- `h1`–`h3`: sentence case as written, `letter-spacing: -0.01em`, weight 600,
  `--text-primary`. Contrast and size carry the hierarchy.
- `.eyebrow`: sans, uppercase, `0.08em`, 11px, `--text-tertiary`. The label above
  every stat.
- `th`: sans, uppercase, `0.06em`, 11px. A `.numeric` column header stays
  monospace.
- `.numeric`: monospace with `font-variant-numeric: tabular-nums`. **Every
  number in a table gets it** — a win column that jitters as digits change
  reads as a broken table, not a live one.
- Words stay sans. Use `font-numeric` for values and compact data tags, not for
  link, button or `<summary>` labels.

---

## 4. Spacing and layout

- Content shell: `--shell-content-max: 1360px`, sidebar `208px`, rail `64px`,
  phone top bar `52px`.
- Page gutters are `16px` on phones and `24px` from `md`; top padding `16px`.
- Table cells are `6px 8px`.
- Section rhythm: `mb-8` between sections, `mb-3` between a heading and its
  content, `p-4` inside cards (`p-3` for compact cards).
- Stat tiles: a `grid-cols-2 sm:grid-cols-4` row of `.card p-3`.
- Tables: full-bleed inside a `.card overflow-x-auto`. Never let the page
  body scroll horizontally — the table scrolls inside its own container.

### Application shell

`src/components/shell/navigation.tsx` is the one list of destinations. It names
only routes that exist; a new destination joins in the change that builds its
page. Detail routes mark their parent (`owns`), so a team page marks Teams; a
child route with its own entry is excluded from its parent (`excludes`).

The sidebar reads, top to bottom: Today, Games, Players and Predictions with no
heading, Teams among them; How It Works alone at the bottom, with no heading,
above the collapse button. The More sheet lists the rest: Teams, then How It
Works under a divider with no heading.

| Width | Navigation |
|---|---|
| under `768px` | top bar, plus bottom tabs: Today, Games, Players, Predictions, More |
| `768–1023px` | icon rail; expanding lays the sidebar over the page, closing on Escape, outside click, navigation or focus leaving |
| `1024px` and up | labelled sidebar; collapsing to the rail moves the page and is remembered |

Sidebar widths are set in CSS so the first paint is right. Only a remembered
collapse is applied after load. The current page is marked by `aria-current`,
the selected surface, mint ink and a mint edge. Rail labels are hidden
visually, never removed. More is a modal sheet: focus moves in, Tab cycles,
Escape, Close and the backdrop return focus to the button.

### Today and Games

Both lead with `DailySlate`: a one-row date strip (five dates on a phone,
seven from `sm`), then compact game cards in one auto-filling grid ordered live,
upcoming, final. One column sits beside the games from `lg` and directly below
them on narrower screens: Trending Players on Today, `StandingsPanel` on
`/games`. Standings are not on Today (owner, 2026-11-30).

`/games` adds All Games, Live, Upcoming and Final filters, a date field and a
team filter, all held in the URL.

Today reads: title, publication time and search; games with that day's Trending
Players beside them; the projection preview directly under the games, in their
column from `lg` (below Trending Players on narrower screens). It has no player list (owner,
2026-11-30): the directory is `/players`. Today shows two weeks of the schedule.
Trending Players exist only for the current and next published days and are
withdrawn for a passed day, when the games take the full width; on the reader's
own day without them the column says they are not published yet. There is no
banner, hero or artwork.

**Projection preview** (`ProjectionPreview`, `lib/projectionPreview.ts`): up to
six `ProjectionCards` for the selected date, highest published points first, from
pre-game issues whose tip-off is still ahead on the reader's clock. It lists
nothing until that clock and the date are read, and says whether a date has no
publication or only started games. It always carries the publication
time, the inconclusive-testing and conditioning notes, a 36-hour staleness
warning and a link to Predictions.

Game state is always a word (`src/lib/gameStatus.ts`). Live and Final come only
from ESPN's current scoreboard. Before the browser has read the clock a game
reads `Checking status` and counts under All Games only. A passed tip-off with no scoreboard row reads
`Checking score` or `Status unavailable`, never `Upcoming`.

### Players

The directory (`/players`) is one compact table: per-game MIN, PTS, REB and AST
over each player's last 20 completed appearances, with GP stating how many were
averaged. It lists every published player (current rosters plus athletes known
from game history), with an "On this slate" view; players off the slate say so
and carry no line or injury status. Without a published slate, the slate
controls are removed rather than disabled. The period is written above the table. Search, game, team, position
and "with a line" filters, a sort menu and sortable headers share it. The table
is fixed-layout so it never scrolls sideways; GP and MIN appear from `sm`, the
line column from `lg`, and below that the line sits under the name.

A profile reads identity, then **estimates** (dashed edges, the words
"Estimate, not a result"), then **actual results**. Estimates keep their
conditioning in words: minutes and statistics assume the player appears,
minutes is a median, ranges are nominal 80%, and testing was inconclusive.

Game history shows the latest **10** (default) or **20** appearances (owner,
2026-11-30). The bars, average, highest, lowest, sample, game log and line
comparison all read the same chosen games: orange bars with the highest in mint
and the chosen one outlined, one statistic at a time. A cut window is "Latest N
of M", never a season average; a shorter history is shown as it is, never
padded, and when the publication carries fewer rows than the range asks for the
page says so. The game log is a closed disclosure. Bars are one tab stop moved
with arrows, Home and End. Line comparison is closed until asked for; over,
under and push carry a shape and a word as well as a colour.

The profile header is compact (small avatar, name, team and position lines, a
short source line). The game chart shows the latest ten completed games, with
Average, High and Low. The signed change above it is the trend calculation, which
keeps its own window of up to 20 games. The separate Performance trends table and
its rolling averages were removed on 2026-12-01. Last 3 Games vs Opponent is
never collapsed. All longer source notes sit in one Source information disclosure at
the foot of the profile.

### Detail on request (owner, 2026-11-30)

The default view carries the number a reader came for, its uncertainty and how
fresh it is. Technical detail sits in a closed disclosure (`Disclosure`, or a
`details` with the same summary style):

| Disclosure | Holds |
|---|---|
| Evidence → Show scores and method | Brier scores, gap to market, calibration error, bootstrap interval, basis, date scored |
| Methodology | simulation count and column definitions for season projections |
| Forecast details | model version, results-used-through cutoff; on an upcoming game, the win chance and timing |
| Source information | coverage and provenance notes |
| After-the-game reconstruction | the backtest for a finished game |

Never behind a disclosure: the Evidence conclusion (such as the market being
more accurate) and the unverified-benchmark notice, inconclusive-testing and
estimate wording, ranges and standard deviations, injury information, stale or
behind warnings, coverage gaps, a concise source and an updated time. No
standard error is displayed anywhere. Provider identifiers and source labels are
never shown. Team strength appears as a ranked order (`StrengthRankings`), not
as rating numbers. Sources and a "Recently checked" record keep one visible line;
the longer sentence opens on request. No preseason-projection or upset-board
page exists; if either returns it belongs in a historical archive.

### Trends and consistency

`src/lib/playerTrends.ts` is the one calculation. Latest 20 appearances, at
least 10, every value present. Two equal windows of 5–10 games at the newest
end (the oldest of an odd sample is left out of the trend only). A change is
**Trending Up** or **Trending Down** only if it is at or beyond ±2.0 points,
±1.0 rebounds or ±1.0 assists **and** at least twice its estimated standard
error, `sqrt((var(recent) + var(previous)) / k)`; everything else is **No Clear
Trend** (adopted 2026-11-30; `docs/phase-11a-trend-evaluation.md`). With no
variation the threshold alone decides. Median and quartiles interpolate
linearly; standard deviation is n−1.

Every classification is a word and a symbol beside its colour (positive green,
stable amber, declining red, insufficient grey). `TREND_RULE_TEXT` is the one
explanation, held in How It Works and the deferred comparison: these describe past
games, some happen by chance and none predicts a game. Never call a label
significant or reliable. Historical spread is not a prediction's uncertainty. No
consistency score. The codes stay `improving`, `declining` and `stable`.

Profiles have no consistency section (removed on owner instruction,
2026-11-30); only the deferred comparison shows one, with columns **Middle half
of games**, **Lowest–highest** and **Game-to-game variation**. Profiles and
comparisons show no 80% range: the
projection ranges on `/forecast` and the simulation ranges on Teams and Season
Projections are the only ones, each labelled where it appears.

### Comparison (deferred)

Not served: `/players/compare` redirects to `/players` until after public
testing (`docs/deferred-features.md`). Nothing links to it. The design below is
kept for restoration.

`/players/compare` holds both choices in the URL (`a=espn:<id>&b=espn:<id>`).
The same player cannot fill both sides. Player 1 is blue with a circle, Player 2
magenta with a square (categorical slots 2 and 3), everywhere both appear.
Sections run: identity, recent averages, game by game, trends, consistency,
estimates. Say plainly when samples, trend windows or projected games differ.
A higher average gets a triangle and weight, never a positive colour: it is not
a rating. The chart aligns games by recency on one zero-based scale, leaves a
gap for a missing value, has a keyboard slider and a full table.

### Trending Players

Trending Players is on Today only, per slate date, ranked by change
(`src/lib/trendingPlayers.ts`). It lists only players who qualify, up to five
each way, and a list may be short or empty; never fill it. It uses no sportsbook line. Posted lines stay
secondary on `/players` and in profiles. The method is in How It Works; "Past
games, not predictions" and the history freshness stay visible. The qualification
counts and the "How these are chosen" disclosure were removed on 2026-12-01.

### Predictions

`/forecast` is titled Predictions and never says Beta. It has two views held in
the URL: Player projections and Game predictions. One line at the top says that
player testing was inconclusive; the test record and the scored record of saved
game predictions sit in "Evidence" disclosures, and the results cutoff sits in
Forecast details. Player projections are one card
per player (owner, 2026-11-30): headshot (initials unless a photo is approved
for that surface), points, rebounds and assists first, then estimated minutes and
"Chance of playing" (never "Plays"), withheld reasons and the issue time. Game
predictions are a compact table with a team mark per side, each side's win chance
and projected score on its own line, headed "Proj." so a projection never reads as
a result. Both views show search and sort; game or date and team sit behind a
Filters button that counts the ones in use and opens for a linked game. Offer a
control only when it can change something. Started games are shown only on
request, even when every listed game has started: the "Show saved
estimates/predictions" controls, the after-tip-off view, or a link to that game.
No game is listed until the reader's clock is read. A profile keeps a started
game's saved estimates closed under "Show saved pre-game estimates". Evidence and
Forecast details are closed at the foot of each view.

No photo approval names the Predictions page, so its cards show initials; Today's
preview uses the `today-props` approval. Every estimate keeps its issue time, 80% range or standard
deviation and conditioning, and a publication without ranges says so rather than
describing ranges. Started games are set aside by default and labelled
when shown; a publication older than 36 hours says so. Estimates issued after
tip-off are never mixed with pre-game ones. A withheld figure is a dash with a
plain reason.

### Head to head (deferred)

Not served: `/predict` redirects to Predictions and nothing links to it
(`docs/deferred-features.md`). Kept for restoration: `/predict` figures are current only while `matchups.json` is for the same season
and every team's rating equals the published power rating
(`lib/matchupFreshness.ts`). Otherwise the page says "Out of date" at the top
and beside the figures. A build older than 36 hours also says that rest and form
may have changed. The result is always labelled with its build date.

### Projection timing

Player projection empty states use `PROJECTION_TIMING`: they generally appear
within 14 hours of tip-off, subject to successful publication.

### How It Works

`/how-it-works` is a plain-language account of data, player history,
estimates, season projections, trends, accuracy and limits. It sits at the
bottom of the sidebar and of the More sheet on phones. Every
claim on it is traceable to code or a published artifact; numbers that move
(such as accuracy figures) link to the page that carries them.

### Game details

Every game leads with `Scoreboard`: away over home, points by period where
published and consistent with the score, and the state as a word. A game not yet
archived follows ESPN in the browser (`LiveGame`): upcoming, live, final,
postponed, checking or unavailable. A score ESPN has not confirmed is a dash.

Upcoming: game prediction, then player projections, availability, meetings,
trends and odds. Completed: prediction vs result first, then team totals and
player box scores. A comparison appears only for a saved pre-game record that
matches the archived result (`lib/gameComparison.ts`) and sealed pre-game
player snapshots (`lib/savedForecast.ts`). Actual figures are large and
primary; saved estimates are smaller and prefixed "Est". The backtest is a
closed disclosure called "After-the-game reconstruction" and is never presented
as a pre-game prediction.

### Teams

| Route | Sidebar | Holds |
|---|---|---|
| `/season` | Teams | the 30 teams with observed record and projected chances, then projected standings |
| `/teams/[abbr]` | marks Teams | current record, season performance, projection, schedule, roster averages |

`/projections` (Season Projections) was removed on 2026-12-01 and redirects
permanently to `/season`. Its team-strength rankings, projected-wins charts and
awards views are no longer rendered; the calculations and artifacts remain.

Observed and projected never share a table without saying which is which:
"Actual results" and "Estimates, not results" head their sections, projections
carry a dashed edge on team pages, and each projection shows its games used and
update time, with a warning past 36 hours while games remain; the simulation
count is under Methodology. Projected standings keep rank, team, projected record, playoffs and NBA
title on a phone; the rest moves to a second line. Cut lines under 6th and 10th
are borders explained in words, never rank colours. There is no standings page;
observed records show in the panel on Games. On `/season`
and the roster, tables fit 320px without sideways scrolling. Charts narrow their
viewBox under 480px so labels stay legible.

---

### Accessibility rules (audited 2026-11-30)

- Text meets 4.5:1. Never fade a panel with opacity to show it is empty; use a
  dashed edge. Text fields and menus take `--field-border` (#747474, 3:1), applied
  in `globals.css` over hairline utilities. Chart marks that carry information
  stay at 3:1 against the panel.
- Phones set `scroll-padding-bottom` and a focus `scroll-margin-top` so keyboard
  focus never lands under the sticky top bar or the tab bar.
- An accessible name starts with the visible words ("PTS: sort by points").
- A team mark beside a written name is `decorative`. Where a phone shows only
  the code, the full name stays in the text for assistive technology.
- Player and team names wrap; do not truncate them.
- A control narrower than 24px needs an equivalent of at least 44px (game
  history bars have Previous game and Next game under 640px).
- A wide table sits in a box that scrolls sideways. Where focus can already
  reach every column (sortable headers) the box needs nothing more; otherwise use
  `SidewaysScroll`, which is a named tab stop only while columns are out of view.
- Table column widths and the table's minimum width are in `rem`, so enlarged
  text widens the table rather than cutting figures off. The minimum must fit a
  320px screen at normal text size.
- Grids of figures use the `.tiles` class (`--cols`, `--tile`, `--gap`) so they
  drop columns as text grows. Rows that pair a name with figures wrap.
- A scroll box is positioned (set in `globals.css`), or screen-reader text inside
  it widens the page.
- One `h1` and one `main` on every page, including not found.

## 5. Components

| Component | Rule |
|---|---|
| `TeamLogo` | Official mark on a **light plate**. NBA logos are authored for light backgrounds and several vanish on black. ESPN marks are requested at 96px from ESPN's resizer, then at the published address, and a missing logo falls back to the abbreviation, never a broken image. |
| `ProbabilityBar` | The number is **always** text beside the bar. A reader cannot read 63% off a bar. |
| `GameCard` | A missing market renders as "no line published", never as a zero edge. A pre-game score reads `vs`, never `– - –`. |
| `ScoreCard` | The compact card on Today and Games. State in words, a dash until a score exists, the loser set back by ink and weight rather than opacity. |
| `Scoreboard` | The matchup table on a game page. Same rules as `ScoreCard`; team names become abbreviations on a phone. |
| `ProjectionCards` | Published player estimates on Predictions and Today’s preview, one card per player. |
| `ProjectionTable` | A team’s player estimates on a game page. Chance and minutes move under the name on a phone. |
| `EvidencePanel` | **Not a tab.** The conclusion is visible; scores and method open on request. |
| `Disclosure` | Closed-by-default Methodology, Forecast details and Source information. |
| `StrengthRankings` | Teams in published strength order, without rating numbers. |
| `CalibrationChart` | Dot area = sample size. Ships a `<details>` table view. |
| `PlayoffBracket` | Geometry is computed in `bracketLayout.ts` and asserted by tests. Never nested flexbox. Pans; never scaled down. |

Team-mark plates use a warm off-white (`--logo-plate: #f4f2ee`), with
`--logo-plate-ink` for the placeholder, rather than pure white. This keeps dark
marks readable without changing the semantic data colours, and it matters more
on a near-black canvas: several NBA marks are near-black and would vanish
straight into it.

---

## 6. Motion

Bounded, and every piece of it is feedback rather than decoration. The
vocabulary is one file (`src/lib/motion.ts`, ported from Pitchverse — one
ease-out curve, two springs) and the full inventory is:

- **Route transition** (`<PageTransition>`, mounted once in the shell):
  enter-only CSS fade-and-rise, 150ms, with a reduced-motion media query. No exit animation — an exit blocks the
  navigation the reader just asked for.
- **The mobile active-tab marker** slides between tabs via a shared
  framer-motion `layoutId`.
- **Probability bars glide** (`.prob-fill` / `.prob-segment`, 800ms) when a
  value changes — the predictor's Swap, a refreshed number.
- **Numbers count** (`<AnimatedNumber>`): the motion value writes straight
  to `textContent`, so no re-renders, and the server markup carries the
  final value so no reader ever sees 0 counting up.
- **`.skeleton-shimmer`** marks loading — a shimmer IS a moving gradient,
  and it moves only while something is genuinely loading.
- Hover transitions on border colour at `0.18s` — and hover fires **only on
  things that navigate** (`a.card`, `.card-link`, rows containing links).
  A static card that brightens promises a click it cannot honour.

No parallax, no scroll-jacking, no continuous ambient motion. Every motion
component renders static markup under `useReducedMotion()`, and
`prefers-reduced-motion: reduce` additionally collapses every CSS duration
to `0.01ms` globally in `globals.css`.

The reason is the product: a page of probabilities that performs on arrival
looks like it is performing rather than reporting. Motion here confirms what
the reader did (navigated, swapped, loaded) — it never happens by itself.

---

## 6a. Backgrounds

**Owner instruction, 2026-10-12: no animated backgrounds. Owner instruction,
2026-11-29: no decorative background gradients or atmosphere either.** The page
is the flat `--background` colour. The former fixed `body::before` gradient
layer and the `--background-atmosphere` token are removed, along with the
earlier court canvas and ambient animation. Existing `hardwood-ambient` storage
is ignored without being cleared or rewritten.

The loading shimmer is the one gradient that remains, because it reports that
something is loading. Chart hover, bracket navigation, route feedback, menu
transitions, probability updates and live-status badges remain meaningful UI.

---

## 7. The honesty rules that are also design rules

These are not editorial preferences — they change what components render:

1. **Absent data renders as absent.** `—`, never `0`. "No line published" and
   "no edge" are different facts and a UI that draws them identically is
   lying about one of them. `pct(null)` returns `—` and there is a test.
2. **Every probability is text.** Colour and bar length are aids; the text is
   the claim.
3. **A backtest is labelled a backtest**, in the accent-warn colour, every
   place it appears.
4. **A result that does not beat its baseline is printed as such.** The
   playoff-series section says plainly that it does not beat "the higher
   seed advances".
5. **The caveat prints on a hit as well as a miss.** A hit read as proof is
   the same error in the flattering direction.

---

## 8. What NOT to add

- **A global search or command palette.** Every destination is at most two taps
  from the chrome, and player and team search stays on Today and Players, which
  already load its index. A shortcut chip advertises a bigger product than this
  is.
- **Animated or decorative backgrounds, gradients, glow, neon, or
  per-component blur.** Surfaces are flat. Charts stay flat, and a gradient never
  stands in for meaning. The loading shimmer remains the one moving gradient.
- **A light theme.** `<html class="dark">` is hardcoded, `:root` is the only
  source of truth, `.dark` is intentionally empty. There is no light surface.
- **Tailwind palette colours.** `text-gray-400` bypasses the token layer.
  Always `text-[var(--text-tertiary)]`.
- **A second place a probability is computed.** The frontend renders
  published JSON. A component that recomputes is a model nobody benchmarked.

## Courtside and filters (2026-09-18)

Courtside adds an interactive matchup, slate selection, team following, and links
into game detail, season and bracket pages. `/lab` adds shareable matchups and
explicit single-game record scenarios; these never modify published probabilities.
Keep the selected game before the slate on phones. Native font stacks remove
build-time font downloads while retaining the sans/monospace hierarchy.

The franchise panel uses stable public abbreviations and works without upcoming
games. Filter state belongs in the URL and browser history. Score ranges are
model-implied normal quantiles of published moments, presented with adjustable
coverage and a plain explanation of assumptions; they do not recompute winner
probabilities or claim empirical calibration for future games.
