# DESIGN.md — CourtGeek

A reusable design reference for this codebase: the tokens, the type, the
spacing, the components, and **the reasoning behind them**. Written in the
[getdesign.md](https://getdesign.md/) format so an agent picking up a new
page produces something that belongs here rather than a generic layout.

The visual language is **CourtGeek charcoal**, approved by the owner on
2026-11-18. It supersedes CourtGeek teal (2026-11-06), which superseded the
walnut Bugatti/Arena theme: deep charcoal canvas, orange-red chrome, warm
neutral featured surfaces, a tight radius scale and pill controls. Monospace
numerics and colour ON DATA that only ever carries meaning are unchanged, and
the validated chart steps carried across the theme change untouched — §2 has
the measurements. Dated QA notes in `docs/` describe the theme of their own
date.

---

## 1. The one-sentence brief

> A consumer sports app in charcoal and orange-red: direct, legible and
> sharp-edged, where every number is monospaced and every colour on data
> means something.

If a change makes the page louder without making a number clearer, it is
wrong.

---

## 2. Colour

**CourtGeek charcoal — owner-approved 2026-11-18**, superseding CourtGeek teal
(2026-11-06), which superseded the walnut Bugatti/Arena theme. The product
changed audience: it is a consumer NBA player-prop app, not an analyst's
workstation, and the charcoal/orange identity belongs to that reader.

What the change did **not** touch is as important as what it did. The four
semantic accents and both categorical chart sets are the same values as under
teal — re-run through `validate_palette.js` against the new surface `#202124`
and passing all six checks unchanged. A series colour follows the entity, not
the decor, so a theme swap is not a licence to repaint data. Only the tokens
that were *teal as such* moved: the gridline, the axis, the sequential ramp,
the logo plate and the light scope.

### Canvas and surfaces

| Token | Value | Used for |
|---|---|---|
| `--background` | `#121214` | the page base and solid fallback |
| `--background-atmosphere` | orange radial and charcoal linear gradients | the static page atmosphere, on one fixed layer |
| `--card-bg` | `#202124` | opaque card colour; chart rings and solid controls use it |
| `--card-surface` | `#26272b` → `#1c1d20` | the `.card` fill |
| `--card-hover` | `#292a2e` | row and nav hover |
| `--input-bg` | `#1a1b1e` | inputs and pill controls |
| `--muted-bg` | `#2e2f34` | bar tracks, inert fills |
| `--nav-bg` | `rgba(17, 18, 20, 0.68)` | translucent shell chrome |
| `--sheet-bg` | `#1b1c1f` | the opaque mobile More sheet |
| `--border-color` | `rgba(255, 255, 255, 0.11)` | hairlines and dividers |
| `--border-hover` | `rgba(250, 84, 47, 0.5)` | hover only |
| `--skeleton-highlight` | `rgba(250, 84, 47, 0.13)` | the loading shimmer sweep |
| `--shadow-sm/md/lg` | soft black | elevation for cards and floating chrome |

**Depth is restrained.** Gradients stay low-contrast and are defined as tokens.
Shadows are soft, with no glow or neon. Card surfaces stay opaque so that
dropdowns and dense tables keep predictable contrast. Translucency belongs to
the shell chrome, and backdrop blur only to the sticky mobile top bar, where
content actually scrolls beneath it. Do not add blur to cards.

### Shape

| Token | Value | Used for |
|---|---|---|
| `--radius-panel` | `10px` | large panels and the More sheet (Tailwind `rounded-lg`) |
| `--radius-card` | `8px` | `.card` |
| `--radius-inner` | `6px` | a card inside a card, date tiles (`rounded-md`) |
| `--radius-small` | `5px` | small elements, logo plates, tooltips (`rounded`, `rounded-sm`) |
| `--radius-pill` | `999px` | buttons, filters, inputs, nav items, status pills (`rounded-full`) |

### Ink

| Token | Value | Used for |
|---|---|---|
| `--text-primary` | `#fcfaf6` | headings, the number that matters |
| `--text-secondary` | `#d6d6da` | body copy |
| `--text-tertiary` | `#a6a6aa` | captions, labels, absent values |

### Light surfaces and selected controls

`.surface-light` (and `.team-schedule`) is a **scoped token override**, not a
second theme. It re-points every surface, ink, control and accent token at once,
so anything placed on it stays legible without knowing it is on a light card:
warm neutral surface `#eceae5`/`#e2dfd8`, ink `#141416`/`#3d3e42`/`#5c5d63`, and
darker accent steps. Its brand step is `#a8400f` at 5.13:1; the first pick
`#b84a12` measured 4.34:1 and was rejected as large-text-only. Today's game
cards, the team schedule and the mobile bottom bar use it. Reserve it for
featured surfaces.

`.is-selected` is the selected state: `--selected-bg` fill with `--selected-text`
ink (orange with near-black text on dark surfaces, a deeper orange with light
text on light surfaces). It re-scopes nested ink so muted text inside stays
readable. The dark-surface ink is near-black `#16100e` and not white for a
measured reason: `#fcfaf6` on `#fa542f` is 3.16:1, which is large text and UI
only. A selected nav label is neither.

### Accents — four signals, one brand hue, and nothing else

`--accent-brand` (`#fa542f`) is **chrome only**: the wordmark, active nav,
selected controls and the focus ring. It never colours a probability, a result,
or a chart series — the four semantic signals below own the data.
`--accent-brand-soft` (`#ff7f5f`) and `--accent-brand-deep` (`#ed361d`) are
further brand steps under the same rule. It measures 5.68:1 on the canvas and
4.89:1 on a card, so the focus ring is legible without a second fill behind it.

`--accent-highlight` (`#f1d82f`) is the yellow of the reference design. It is a
**chrome** highlight for the Today hero's featured surface and nothing else —
it is not a fifth signal, and it never colours a stat, a probability or a chart
series. Stage 1 defines it; Stage 2 is the first page to use it.

| Token | Value | Means |
|---|---|---|
| `--accent-primary` | `#6fd08c` | positive, favoured, model edge, playoff berth |
| `--accent-warn` | `#e6b84f` | uncertainty, play-in band, champion, backtest label |
| `--accent-loss` | `#ef8a80` | negative, eliminated, a miss |
| `--accent-info` | `#a9dcf5` | links and informational text **only** |

All four, and the live text `#f19088`, clear 4.5:1 on the opaque card colour
`#202124` and on the hover step `#292a2e`. They are the **same four values** as
under the teal theme: re-measured on the charcoal card they read 8.49:1,
8.69:1, 6.61:1 and 10.92:1, so none of them needed a new step. `.surface-light` carries its own
darker steps. Inline links in prose and section headings keep a visible
underline, including footers.

The root declares `color-scheme: dark` so native date/select controls inherit
the same theme on every page under either system preference. Wide evidence
tables use labeled focusable scroll regions for keyboard readers on phones.

**Colour carries meaning only, never decoration.** A hue that is not one of
these four is not saying anything, and should be a neutral grey. If a new
state needs a colour, first ask whether it is really one of these four. The
brand orange is the sharpest test of this rule under the new theme: it is
everywhere in the chrome and must stay out of the data.

### Chart colour is VALIDATED, not chosen

Chart series use their own tokens because a chart mark is a different job
from a link or a caption:

| Token | Value | Slot |
|---|---|---|
| `--viz-model` | `#5fa657` | categorical 1 — this model |
| `--viz-market` | `#3987e5` | categorical 2 — the closing line |
| `--viz-reference` | `#83858c` | de-emphasis: baselines, the ideal diagonal |
| `--viz-grid` / `--viz-axis` | `#2e2f34` / `#45464c` | recessive gridlines and axes |
| `--viz-seq-1..5` | `#8a3a19` → `#fcb182` | sequential, one hue; reserved, no component reads it today |
| `--viz-cat-1..3` | `#5fa657`, `#3987e5`, `#c25ba6` | categorical, for team identity |
| `--viz-cat-field` | `#74767c` | the aggregated tail, deliberately recessive |

The series hexes are unchanged by **either** theme. On 2026-11-06 the dataviz
validator was run against the teal card `#12302f`; on 2026-11-18 it was re-run
against the charcoal card `#202124`, because a validation performed on a
surface that no longer exists proves nothing. Both the model/market pair and
the three-team set passed every check again, with identical margins (worst
adjacent ΔE 24.2 protan, 24.9 normal; worst all-pairs ΔE 10.6 protan, 21.4
normal). Re-run it before changing any series hex, and re-run it whenever the
surface changes.

Three tokens **did** have to move, because they were teal as such rather than
validated steps: the gridline, the axis and the `--viz-reference` grey are now
neutral, and the sequential ramp is re-stepped in the brand hue. The ramp was
checked with `validateOrdinal` against `#202124`: lightness monotone, every
adjacent ΔL ≥ 0.06, hue spread 6°, dark end 2.07:1 on the surface. A
better-looking first ramp beginning at `#3d1a0d` **failed** that last check at
1.04:1 — it was invisible on the card it sits on. **The first attempt used `--accent-info` for the market series and
failed two checks** — L 0.877 is far outside the 0.48–0.67 band and chroma 0.043
reads as grey. Data text colours are not chart marks: `--viz-model` stays
`#5fa657` while `--accent-primary` is a lighter step for small text.

Tritan separation for the green/blue pair is ΔE 5.7, which is only legal
**with secondary encoding**, so both series are always direct-labelled as
well as coloured. That is a requirement, not styling.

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
truncation. Tritan separation for the trio is below the floor (the 2026-11-06
and 2026-11-18 runs both reported 5.7; earlier runs 4.6), so a team is ALWAYS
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

- Content shell: `--shell-content-max: 1160px`, sidebar `220px`, topbar `56px`.
- Section rhythm: `mb-8` between sections, `mb-3` between a heading and its
  content, `p-4` inside cards (`p-5` for a hero card).
- Stat tiles: a `grid-cols-2 sm:grid-cols-4` row of `.card p-3`.
- Tables: full-bleed inside a `.card overflow-x-auto`. Never let the page
  body scroll horizontally — the table scrolls inside its own container.

---

## 5. Components

| Component | Rule |
|---|---|
| `TeamLogo` | Official mark on a **light plate**. NBA logos are authored for light backgrounds and several vanish on black. Missing logo falls back to the abbreviation, never a broken image. |
| `ProbabilityBar` | The number is **always** text beside the bar. A reader cannot read 63% off a bar. |
| `GameCard` | A missing market renders as "no line published", never as a zero edge. A pre-game score reads `vs`, never `– - –`. |
| `EvidencePanel` | **Not a tab.** Every percentage on the site is unfalsifiable without it. |
| `CalibrationChart` | Dot area = sample size. Ships a `<details>` table view. |
| `PlayoffBracket` | Geometry is computed in `bracketLayout.ts` and asserted by tests. Never nested flexbox. Pans; never scaled down. |

Team-mark plates use a warm off-white (`--logo-plate: #f4f2ee`), with
`--logo-plate-ink` for the placeholder, rather than pure white. This keeps dark
marks readable without changing the semantic data colours, and it matters more
under charcoal than it did under teal: several NBA marks are near-black and
would vanish straight into the canvas.

---

## 6. Motion

Bounded, and every piece of it is feedback rather than decoration. The
vocabulary is one file (`src/lib/motion.ts`, ported from Pitchverse — one
ease-out curve, two springs) and the full inventory is:

- **Route transition** (`<PageTransition>`, mounted once in the shell):
  enter-only CSS fade-and-rise, 150ms, with a reduced-motion media query. No exit animation — an exit blocks the
  navigation the reader just asked for.
- **The mobile active-tab pill** slides between tabs via a shared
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

## 6a. Static sports backgrounds

**Owner instruction, 2026-10-12: remove animated backgrounds entirely. It still
applies under the teal theme.** The page atmosphere (`--background-atmosphere`)
is a static gradient painted once on a fixed `body::before` layer. It has no
keyframes, listeners or animation frames, it never repaints on scroll, and it
cannot add overflow. Every page uses this shell under either system color
preference; the app still has one deliberate dark theme.

The former chalk court canvas, perpetual game simulation, drifting ember
layers, plank gradients, CSS keyframes, Court dial and pre-paint preference
script are deleted. This includes the resize/visibility/preference listeners
and animation-frame loop. No hidden background continues rendering, and no
reduced-motion still remains. Existing `hardwood-ambient` storage is ignored
without being cleared or rewritten.

Decorative background motion is no longer an exception to the design rules.
Chart hover, bracket navigation, route feedback, menu transitions, probability
updates, live-status badges and actual loading skeletons remain meaningful UI.
Historical Court screenshots and investigations remain in their dated QA docs;
see [current scope and verification](STATIC_BACKGROUND_2026-10.md).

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

- **A global search or command palette.** Every destination is one tap from
  the chrome; a shortcut chip advertises a bigger product than this is.
- **Animated or decorative backgrounds, glow, neon, or per-component blur.**
  Gradients, shadows and translucency are allowed only as the restrained tokens
  in §2. Charts stay flat, and a gradient never stands in for meaning. The
  loading shimmer remains the one moving gradient in the product.
- **A light theme.** `<html class="dark">` is hardcoded, `:root` is the only
  source of truth, `.dark` is intentionally empty. `.surface-light` is a scoped
  surface, not a theme toggle.
- **Tailwind palette colours.** `text-gray-400` bypasses the token layer.
  Always `text-[var(--text-tertiary)]`.
- **A second place a probability is computed.** The frontend renders
  published JSON. A component that recomputes is a model nobody benchmarked.

## Forecast Lab (2026-09-18)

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
