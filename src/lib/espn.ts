/**
 * Player box scores, read from ESPN at request time.
 *
 * **Deliberately NOT in the warehouse.** The warehouse holds what the model
 * consumes: results, team totals, prices. Player lines are 31,844 games times
 * thirty-odd athletes — hundreds of megabytes of JSON that no forecast reads,
 * committed to a repository, to render a page nobody may open. This fetch is
 * scoped to the one game a reader asked for, cached for a day, and stays out
 * of the model's data path entirely.
 *
 * **`site.web.api.espn.com`, never `site.api`.** The latter is fronted by an
 * Akamai config that 403s datacentre IPs and returns no CORS headers, so the
 * failure appears only in deployment and looks like a bug in this code. That
 * lesson is written down in CLAUDE.md and re-stated here because this is a
 * new call site.
 *
 * **A failure returns null, and the page says the box score is unavailable.**
 * It never blocks the parts of the page that come from our own artifacts: the
 * forecast, the quarters and the result are ours, and an ESPN outage must not
 * take them down with it.
 */

import { providerId, type AthleteIdentity } from '@/lib/athleteIdentity'

const SUMMARY =
  'https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/summary'
/* `/injuries`, NOT `/teams/injuries` — the latter answers 400 "Failed to get
   league teams summary" for every request, and because every reader here
   fails soft, the page said "No injury report" forever instead of erroring.
   A wrong URL that degrades gracefully is harder to notice than one that
   crashes; this one shipped and was caught only by querying ESPN directly. */
const INJURIES =
  'https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/injuries'

/* The summary is fetched only for games already in the archive (the page
   scopes the call to the played branch), and a game reaches the archive via
   the daily history build — hours after the final buzzer, when ESPN's
   document is final. So the response is immutable and is cached with NO
   revalidation timer: a fetch-level `revalidate` here would drag the whole
   route's ISR period down to it (lowest fetch wins) and re-render every
   crawled archive URL on that clock, which is the billing bug the route
   comment in games/[id]/page.tsx describes. Errors are not cached, so a
   transient ESPN failure retries on the next request. */

/**
 * Hard ceiling on any single ESPN request.
 *
 * **A build must never be able to hang on somebody else's server.** Without
 * this, a slow ESPN turns `next build` into a 60-second-per-page timeout and
 * three retries of it — which is what happened the first time the injuries
 * call was added to the prerender path, on 60 upcoming-game pages at once.
 * Eight seconds is generous for a JSON document and short enough that sixty
 * consecutive failures still finish inside a normal build.
 *
 * The failure mode is already correct everywhere this is used: a timeout is
 * an aborted fetch, an aborted fetch throws, and every reader here catches
 * and returns null or an explicit unavailable result. The page then says
 * the data is unavailable, which is true.
 */
const TIMEOUT_MS = 8_000

/**
 * One summary fetch, shared by every consumer of it on this page.
 *
 * The box score and the win probability curve come from the same document.
 * Next dedupes identical `fetch` calls within a render pass, so calling this
 * twice on one page is one request — but only if the URL and options match
 * exactly, which is why there is one function rather than two call sites
 * that happen to agree today.
 */
async function summary(gameId: string): Promise<any | null> {
  try {
    const response = await fetch(`${SUMMARY}?event=${encodeURIComponent(gameId)}`, {
      cache: 'force-cache',
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    if (!response.ok) return null
    return await response.json()
  } catch {
    return null
  }
}

export interface PlayerLine {
  id: string
  provider: 'espn'
  name: string
  shortName: string
  position: string | null
  jersey: string | null
  starter: boolean
  didNotPlay: boolean
  reason: string | null
  /** Keyed by ESPN's own column name: MIN, PTS, FG, 3PT, REB, AST, … */
  stats: Record<string, string>
}

export interface TeamBoxScore {
  teamId: string
  abbreviation: string | null
  displayName: string | null
  logo: string | null
  /** Column order exactly as ESPN publishes it. */
  labels: string[]
  players: PlayerLine[]
  totals: Record<string, string>
  leaders: Array<{ label: string; player: string; fullName: string; identity: AthleteIdentity | null; value: string }>
}

export interface GameBoxScore {
  gameId: string
  teams: TeamBoxScore[]
}

/* The three lines a reader asks for first. Derived from the box score we
   already parsed rather than from ESPN's separate `leaders` block, which is
   a second source for the same fact and can disagree with the table printed
   directly beneath it. */
const LEADER_COLUMNS: Array<[string, string]> = [
  ['PTS', 'Points'],
  ['REB', 'Rebounds'],
  ['AST', 'Assists'],
]

export async function getEspnBoxScore(
  gameId: string,
): Promise<GameBoxScore | null> {
  return parseBoxScore(await summary(gameId), gameId)
}

/** Pure parse of a summary document's box score; shared with the live poll. */
export function parseBoxScore(payload: any, gameId: string): GameBoxScore | null {
  if (payload?.header?.id && String(payload.header.id) !== gameId) return null
  const blocks = payload?.boxscore?.players
  if (!Array.isArray(blocks) || !blocks.length) return null

  const teams: TeamBoxScore[] = []
  for (const block of blocks) {
    const statistics = block?.statistics?.[0]
    const labels: string[] = Array.isArray(statistics?.names)
      ? statistics.names
      : []
    if (!labels.length) continue

    const players: PlayerLine[] = (statistics.athletes ?? []).map(
      (entry: any) => ({
        id: providerId(entry?.athlete?.id) ?? '',
        provider: 'espn',
        name: entry?.athlete?.displayName ?? 'Unknown',
        shortName: entry?.athlete?.shortName ?? entry?.athlete?.displayName ?? '',
        position: entry?.athlete?.position?.abbreviation ?? null,
        jersey: entry?.athlete?.jersey ?? null,
        starter: Boolean(entry?.starter),
        didNotPlay: Boolean(entry?.didNotPlay),
        reason: entry?.reason ?? null,
        stats: zip(labels, entry?.stats),
      }),
    )

    teams.push({
      teamId: String(block?.team?.id ?? ''),
      abbreviation: block?.team?.abbreviation ?? null,
      displayName: block?.team?.displayName ?? null,
      logo: block?.team?.logo ?? null,
      labels,
      players,
      totals: zip(labels, statistics?.totals),
      leaders: leadersFrom(players),
    })
  }

  return teams.length ? { gameId, teams } : null
}

function zip(labels: string[], values: unknown): Record<string, string> {
  const out: Record<string, string> = {}
  if (!Array.isArray(values)) return out
  labels.forEach((label, i) => {
    const value = values[i]
    if (value !== undefined && value !== null && value !== '') {
      out[label] = String(value)
    }
  })
  return out
}

/* ------------------------------------------------------ win probability */

export interface WinProbabilityPoint {
  /** ESPN's own play index — monotone, and the only ordering it publishes. */
  sequence: number
  /** Home win probability at that moment, 0–1. */
  homeWinPercentage: number
  /** Score after the play, when ESPN carries it. */
  homeScore: number | null
  awayScore: number | null
  period: number | null
  clock: string | null
}

export interface WinProbability {
  gameId: string
  points: WinProbabilityPoint[]
  /** The single largest single-play swing, which is the story of the game. */
  biggestSwing: {
    delta: number
    toward: 'home' | 'away'
    from: number
    to: number
    period: number | null
    clock: string | null
  } | null
  /** How far the home side fell before winning. Null when they lost. */
  comebackFrom: number | null
}

/**
 * ESPN's in-game win probability curve, for a game that has finished.
 *
 * **This is ESPN's number, not ours, and the page says so.** It is a
 * different model with different inputs — time, score and possession, none
 * of which this project's forecaster has ever seen. Rendering it beside our
 * pre-game probability is a comparison of two things that answer different
 * questions, and conflating them would put a number on the accuracy page
 * that no benchmark here produced.
 *
 * It earns its place because the game page already prints a running score
 * per quarter, and "when it got away from them" is a shape rather than a
 * sentence. The curve is what a reader arriving from a search result expects
 * to find and is the last thing on this page that was missing.
 *
 * Fetched at request time and cached for a day, on the same terms and for
 * the same reasons as the box score above: it is not model input, so it does
 * not belong in the warehouse.
 */
export async function getEspnWinProbability(
  gameId: string,
): Promise<WinProbability | null> {
  const payload = await summary(gameId)
  const raw = payload?.winprobability
  if (!Array.isArray(raw) || raw.length < 2) return null

  const points: WinProbabilityPoint[] = []
  for (const entry of raw) {
    // `Number(null)` is 0, and 0 is a legal probability — so a null entry
    // coerced through Number() draws a hard spike to the floor and reads as
    // "the home team had no chance at that moment". Rejected before the
    // conversion, not after it.
    const value = entry?.homeWinPercentage
    if (value === null || value === undefined || value === '') continue
    const p = Number(value)
    if (!Number.isFinite(p) || p < 0 || p > 1) continue
    points.push({
      sequence: Number(entry?.playId ?? entry?.sequenceNumber ?? points.length),
      homeWinPercentage: p,
      homeScore: numberOrNull(entry?.homeScore),
      awayScore: numberOrNull(entry?.awayScore),
      period: numberOrNull(entry?.period?.number ?? entry?.period),
      clock: entry?.clock?.displayValue ?? null,
    })
  }
  if (points.length < 2) return null

  return {
    gameId,
    points,
    biggestSwing: biggestSwing(points),
    comebackFrom: comebackFrom(points),
  }
}

function biggestSwing(points: WinProbabilityPoint[]): WinProbability['biggestSwing'] {
  let best: WinProbability['biggestSwing'] = null
  for (let i = 1; i < points.length; i += 1) {
    const from = points[i - 1].homeWinPercentage
    const to = points[i].homeWinPercentage
    const delta = Math.abs(to - from)
    if (!best || delta > best.delta) {
      best = {
        delta,
        toward: to > from ? 'home' : 'away',
        from,
        to,
        period: points[i].period,
        clock: points[i].clock,
      }
    }
  }
  return best
}

/**
 * The low-water mark of the side that ended up winning.
 *
 * Returned as the winner's own lowest probability, so the caller does not
 * have to know which side that was. Null when the curve never dipped below
 * even money for them — a game nobody came back in.
 */
function comebackFrom(points: WinProbabilityPoint[]): number | null {
  const final = points[points.length - 1].homeWinPercentage
  const homeWon = final >= 0.5
  let lowest = 1
  for (const point of points) {
    const forWinner = homeWon
      ? point.homeWinPercentage
      : 1 - point.homeWinPercentage
    if (forWinner < lowest) lowest = forWinner
  }
  return lowest < 0.5 ? lowest : null
}

/* -------------------------------------------------------------- injuries */

export interface InjuryEntry {
  athleteId?: string
  player: string
  position: string | null
  status: string
  /** "Left foot fracture", assembled from ESPN's parts. */
  detail: string | null
  /** ESPN's own expected return, when it publishes one. */
  returnDate: string | null
  date: string | null
}

export interface TeamInjuries {
  teamId: string
  displayName: string
  entries: InjuryEntry[]
  /** Invalid nested entries must never turn into an apparently empty report. */
  coverage: 'complete' | 'partial'
}

export type InjuryReportData =
  | { status: 'available'; teams: TeamInjuries[] }
  | { status: 'unavailable'; reason: 'http' | 'request' | 'payload' }

/**
 * Who is unavailable, as ESPN reports it right now.
 *
 * **Nothing here adjusts a probability, and that is a deliberate limit
 * rather than an unfinished feature.** The model knows nothing about who is
 * playing; this is the single largest gap in it and CLAUDE.md says so. The
 * temptation on seeing an injury list is to reach for a rating adjustment,
 * and it must be resisted here for a reason that is not squeamishness:
 * **ESPN's injury endpoint is a snapshot of today with no historical
 * archive**, so an availability-adjusted rating cannot be walk-forward
 * tested against this corpus at all. It could only be validated forward,
 * from zero, over years. A number this project cannot benchmark is a number
 * it does not publish.
 *
 * So this is descriptive: it is shown, sourced and timestamped, next to a
 * forecast that explicitly has not read it. That is the honest version, and
 * it is also the thing a reader actually wants before an 8pm tip.
 *
 * **Matched on display name, because ESPN's team blocks here carry only
 * `id` and `displayName`.** There is no abbreviation on this endpoint, and
 * filtering on one silently matched nothing. The names come from the same
 * ESPN `displayName` the warehouse stored, so the comparison is exact.
 */
/* Six hours, not one. This fetch runs only on the upcoming branch, but its
   revalidate sets the ISR clock for all 60 prerendered game pages (lowest
   fetch wins) — at one hour that was ~1,440 page re-renders a day, a third
   of the free tier's monthly ISR-write allowance on its own. Injuries are a
   descriptive block beside a forecast that has not read them; six hours is
   fresh enough for a day-to-day tag and 24x cheaper than the old clock. */
const INJURIES_REVALIDATE_SECONDS = 21_600

export async function getEspnInjuries(
  teamNames: string[],
  live = false,
): Promise<InjuryReportData> {
  let response: Response
  try {
    response = await fetch(INJURIES, {
      ...(live ? { cache: 'no-store' as const } : { next: { revalidate: INJURIES_REVALIDATE_SECONDS } }),
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
  } catch {
    return { status: 'unavailable', reason: 'request' }
  }
  if (!response.ok) return { status: 'unavailable', reason: 'http' }
  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    return { status: 'unavailable', reason: 'payload' }
  }
  const blocks = injuryObject(payload)?.injuries
  if (!Array.isArray(blocks)) return { status: 'unavailable', reason: 'payload' }

  const wanted = new Set(
    teamNames.filter(Boolean).map((name) => name.trim().toLowerCase()),
  )
  const out: TeamInjuries[] = []
  let namedBlocks = 0

  for (const raw of blocks) {
    const block = injuryObject(raw)
    const displayName = injuryText(block?.displayName)
    if (!displayName) continue
    namedBlocks += 1
    if (wanted.size && !wanted.has(displayName.toLowerCase())) continue
    const rawEntries = block?.injuries
    let partial = !Array.isArray(rawEntries)
    const entries: InjuryEntry[] = []
    for (const rawEntry of Array.isArray(rawEntries) ? rawEntries : []) {
      const entry = injuryObject(rawEntry)
      const athlete = injuryObject(entry?.athlete)
      const player = injuryText(athlete?.displayName)
      const status = injuryText(entry?.status)
      if (!player || !status) {
        partial = true
        continue
      }
      const details = injuryObject(entry?.details)
      const athleteId = providerId(athlete?.id)
      entries.push({
        ...(athleteId ? { athleteId } : {}),
        player,
        position: injuryText(injuryObject(athlete?.position)?.abbreviation),
        status,
        detail: describeInjury(details),
        returnDate: injuryDate(details?.returnDate),
        date: injuryDate(entry?.date),
      })
    }
    // Preserve explicit empty reports. Duplicate team blocks are ambiguous,
    // so retain their usable entries while marking coverage as incomplete.
    const existing = out.find((team) => team.displayName.toLowerCase() === displayName.toLowerCase())
    if (existing) {
      existing.coverage = 'partial'
      existing.entries = existing.entries.concat(entries).sort(byStatusSeverity)
      continue
    }
    out.push({
      teamId: providerId(block?.id) ?? '',
      displayName,
      entries: entries.sort(byStatusSeverity),
      coverage: partial ? 'partial' : 'complete',
    })
  }
  return blocks.length > 0 && namedBlocks === 0
    ? { status: 'unavailable', reason: 'payload' }
    : { status: 'available', teams: out }
}

function injuryObject(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
}

function injuryText(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

/** A provider date, never a fetch/render timestamp or a permissive Date.parse guess. */
export function injuryDate(value: unknown): string | null {
  const text = injuryText(value)
  if (!text) return null
  const parts = /^(\d{4}-\d{2}-\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,3})?)?(Z|[+-]\d{2}:\d{2}))?$/.exec(text)
  if (!parts) return null
  const day = new Date(`${parts[1]}T00:00:00Z`)
  if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0, 10) !== parts[1]) return null
  if (parts[2] && (Number(parts[2]) > 23 || Number(parts[3]) > 59 || Number(parts[4] ?? 0) > 59)) return null
  return Number.isFinite(Date.parse(text)) ? text : null
}

/**
 * "Left foot fracture" from ESPN's separate fields.
 *
 * ESPN fills unknown parts with the literal "Not Specified", which
 * concatenates into "Right achilles not specified" — worse than saying
 * nothing, because it reads as a diagnosis. Those tokens are dropped, and
 * null comes back when nothing informative survives, so the caller renders
 * no detail rather than a stray separator.
 */
const UNINFORMATIVE = new Set(['', 'not specified', 'unspecified', 'n/a', 'none'])

function describeInjury(details: Record<string, unknown> | null): string | null {
  if (!details) return null
  const parts = [details.side, details.type, details.detail]
    .filter(
      (part): part is string =>
        typeof part === 'string' && !UNINFORMATIVE.has(part.trim().toLowerCase()),
    )
    .map((part: string) => part.trim())
  if (!parts.length) return null
  // Side and body part read as proper nouns from ESPN ("Left", "Foot"); only
  // the first word of the phrase should be capitalised.
  const phrase = parts.join(' ')
  return phrase.charAt(0).toUpperCase() + phrase.slice(1).toLowerCase()
}

/* Out before Doubtful before Questionable before Day-To-Day. A reader
   scanning this strip is looking for who is definitely missing; an
   alphabetical list buries that under whoever has an early surname. */
const STATUS_ORDER = ['out', 'suspension', 'doubtful', 'questionable', 'day-to-day']

function byStatusSeverity(a: InjuryEntry, b: InjuryEntry): number {
  const rank = (entry: InjuryEntry) => {
    const key = entry.status.toLowerCase().replace(/\s+/g, '-')
    const index = STATUS_ORDER.indexOf(key)
    return index === -1 ? STATUS_ORDER.length : index
  }
  return rank(a) - rank(b) || a.player.localeCompare(b.player)
}

function numberOrNull(value: unknown): number | null {
  const out = Number(value)
  return Number.isFinite(out) ? out : null
}

/**
 * The top line in each headline category.
 *
 * Ties are reported as the first player in ESPN's order rather than as a
 * list: a leader row is a headline, and "A, B and C with 8 assists" in a
 * three-column strip wraps into something nobody reads. The full table
 * beneath it carries every number, so nothing is hidden — only ranked.
 */
function leadersFrom(players: PlayerLine[]): TeamBoxScore['leaders'] {
  const out: TeamBoxScore['leaders'] = []
  for (const [column, label] of LEADER_COLUMNS) {
    let best: { player: PlayerLine; value: number } | null = null
    for (const player of players) {
      if (player.didNotPlay) continue
      const raw = player.stats[column]
      const value = Number(raw)
      if (!Number.isFinite(value)) continue
      if (!best || value > best.value) best = { player, value }
    }
    if (best && best.value > 0) {
      out.push({
        label,
        player: best.player.shortName || best.player.name,
        fullName: best.player.name,
        identity: best.player.id ? { provider: best.player.provider, id: best.player.id } : null,
        value: String(best.value),
      })
    }
  }
  return out
}
