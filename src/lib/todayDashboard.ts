/**
 * Values the Today dashboard displays, derived in one place rather than in
 * the components that show them.
 *
 * Everything here is **descriptive arithmetic over published box scores** —
 * a mean and a count of games that already happened. There is no model, no
 * probability and no projection: `SlatePropMarket.values` is a published
 * series for a market, and a null in it is a game the history does not
 * publish, which is skipped rather than treated as a zero.
 *
 * This lives in `lib` for the same reason `prominence` does: a component
 * that derives its own numbers is a second calculation nobody tested.
 */

import { easternDay } from './courtside'
import type { SlatePlayer, SlatePropMarket } from './allPlayersToday'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import type { PropKey } from './propObservation'

export interface RecentAverage {
  /** Mean of the published values, or null when none were published. */
  mean: number | null
  /** How many of the window's games published a value. */
  sample: number
  /** Games in the window with no published value. */
  missing: number
}

export function recentAverage(values: ReadonlyArray<number | null>): RecentAverage {
  const published = values.filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  return {
    mean: published.length ? published.reduce((a, b) => a + b, 0) / published.length : null,
    sample: published.length,
    missing: values.length - published.length,
  }
}

/** Matches the published contract's widest window; a test holds them equal. */
export const TODAY_HISTORY_GAMES = 20

/**
 * The same player with every displayed figure taken from up to twenty
 * appearances: each market's series, the dates, and the minutes average and
 * game count the tiles show. The slate order is settled before this and is not
 * recomputed.
 */
export function withRecentHistory(player: SlatePlayer, history: PlayerHistoryArtifact | null): SlatePlayer {
  const rows = history?.players[`espn:${player.athleteId}`]?.observations.slice(-TODAY_HISTORY_GAMES) ?? []
  const market = (key: PropKey) => ({ ...player.markets[key], values: rows.map((row) => row[key]) })
  return {
    ...player,
    dates: rows.map((row) => row.date_utc),
    markets: { pts: market('pts'), reb: market('reb'), ast: market('ast') },
    prominence: { ...player.prominence, minutes: recentAverage(rows.map((row) => row.minutes)).mean, games: rows.length },
  }
}

/** The published series for one market, oldest first, with its average. */
export interface RecentSeries extends RecentAverage {
  values: Array<number | null>
  /** The highest published value, for the chart's one direct label. */
  peak: number | null
  /** The consensus line, when a book posted one. Never an estimate. */
  line: number | null
  books: number
}

export function recentSeries(market: SlatePropMarket): RecentSeries {
  const average = recentAverage(market.values)
  const published = market.values.filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  return {
    ...average,
    values: [...market.values],
    peak: published.length ? Math.max(...published) : null,
    line: market.line,
    books: market.books,
  }
}

/** PTS, REB and AST averages for the stat tiles, plus observed minutes. */
export interface FeaturedTotals {
  pts: RecentAverage
  reb: RecentAverage
  ast: RecentAverage
  /** Average minutes over the same window; already derived in `prominence`. */
  minutes: number | null
  games: number
}

export function featuredTotals(player: SlatePlayer): FeaturedTotals {
  return {
    pts: recentAverage(player.markets.pts.values),
    reb: recentAverage(player.markets.reb.values),
    ast: recentAverage(player.markets.ast.values),
    minutes: player.prominence.minutes,
    games: player.prominence.games,
  }
}

export interface DashboardDay {
  /** The slate date as the artifact gives it (Eastern day, YYYY-MM-DD). */
  day: string
  /** Day of the month, for the compact picker. */
  dayOfMonth: string
  weekday: string
  games: number
}

/**
 * The date strip. Built from the games actually on the displayed slate, so
 * it never offers a day the build has no schedule for.
 */
/**
 * The Eastern slate date a tip-off belongs to, or null if it is unreadable.
 *
 * Delegates to the app's existing `easternDay` rather than formatting a
 * second way: the slate's idea of "which day" has to be the same one
 * `lib/slate.ts` and the games page already use, or the dashboard could show
 * a different day's games than the rest of the site. `easternDay` throws on
 * an invalid date, so the guard lives here.
 */
export function slateDay(commence: string, timeZone = EASTERN_TIME_ZONE): string | null {
  if (Number.isNaN(new Date(commence).getTime())) return null
  return timeZone === EASTERN_TIME_ZONE
    ? easternDay(commence)
    : new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' })
        .format(new Date(commence))
}

export function dashboardDays(
  games: ReadonlyArray<{ commence: string }>,
  timeZone = EASTERN_TIME_ZONE,
): DashboardDay[] {
  const byDay = new Map<string, number>()
  for (const game of games) {
    const day = slateDay(game.commence, timeZone)
    if (day) byDay.set(day, (byDay.get(day) ?? 0) + 1)
  }
  return [...byDay.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([day, count]) => {
    // Parsed as UTC noon so the label cannot slip a day either way.
    const at = new Date(`${day}T12:00:00Z`)
    return {
      day,
      dayOfMonth: String(at.getUTCDate()),
      weekday: at.toLocaleDateString('en-US', { timeZone: 'UTC', weekday: 'short' }),
      games: count,
    }
  })
}

/* ── Eastern timestamps ──────────────────────────────────────────────────
 *
 * **Never `toLocaleString` for anything the server renders.** That function
 * asks CLDR to join the fields, and the joining text is data that ships with
 * the ICU build: CLDR 42 (ICU 72) changed the en-US date–time connector from
 * `", "` to `" at "` and the space before AM/PM from U+0020 to U+202F. A page
 * rendered by one ICU and hydrated by another therefore disagrees on its own
 * text — `Nov 11, 12:27 PM` against `Nov 11 at 12:27 PM` — and React throws.
 * It is invisible in development whenever Node and the browser happen to
 * carry the same CLDR, which is exactly how it reaches production.
 *
 * So the formatters below take only *typed field values* out of
 * `formatToParts` and supply every separator themselves. Not one character of
 * CLDR punctuation survives into the output, and the hour is read on `h23`
 * and converted here, so even AM/PM is ours rather than the locale's. What
 * stays with Intl is the only part that must: the zone and its DST rules.
 */

export const EASTERN_TIME_ZONE = 'America/New_York'

interface EasternParts {
  month: string
  day: string
  hour12: number
  minute: string
  period: 'AM' | 'PM'
}

function easternParts(value: string | Date, timeZone = EASTERN_TIME_ZONE): EasternParts | null {
  const at = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(at.getTime())) return null
  const parts: Partial<Record<Intl.DateTimeFormatPartTypes, string>> = {}
  for (const part of new Intl.DateTimeFormat('en-US', {
    timeZone,
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    // `hour12: false` renders midnight as "24" on some ICU builds; h23 pins
    // it to 00–23 everywhere, and the 12-hour clock is derived below.
    hourCycle: 'h23',
  }).formatToParts(at)) {
    if (part.type !== 'literal') parts[part.type] = part.value
  }
  const hour = Number(parts.hour)
  if (!parts.month || !parts.day || !parts.minute || !Number.isFinite(hour)) return null
  return {
    month: parts.month,
    day: parts.day,
    hour12: hour % 12 || 12,
    minute: parts.minute,
    period: hour < 12 ? 'AM' : 'PM',
  }
}

/** `7:30 PM ET`. Tip-off as a reader in the slate's own zone reads it. */
export function tipoffLabel(commence: string, timeZone = EASTERN_TIME_ZONE): string | null {
  const parts = easternParts(commence, timeZone)
  return parts && `${parts.hour12}:${parts.minute} ${parts.period} ET`
}

/** `Nov 11, 12:27 PM ET`. When a publication was made. */
export function publishedLabel(iso: string, timeZone = EASTERN_TIME_ZONE): string | null {
  const parts = easternParts(iso, timeZone)
  return parts && `${parts.month} ${parts.day}, ${parts.hour12}:${parts.minute} ${parts.period} ET`
}

/** `01:09` on a 24-hour clock, for the top bar. */
export function easternClock(value: Date, timeZone = EASTERN_TIME_ZONE): string | null {
  const at = value
  if (Number.isNaN(at.getTime())) return null
  const parts: Partial<Record<Intl.DateTimeFormatPartTypes, string>> = {}
  for (const part of new Intl.DateTimeFormat('en-US', {
    timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(at)) {
    if (part.type !== 'literal') parts[part.type] = part.value
  }
  return parts.hour && parts.minute ? `${parts.hour}:${parts.minute}` : null
}
