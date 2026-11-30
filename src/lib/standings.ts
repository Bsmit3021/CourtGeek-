/**
 * Actual current-season records and conference ranks, as ESPN publishes them.
 *
 * A separate contract from `TeamProjection`: nothing here is modelled, and
 * nothing in the forecast reads this. ESPN's `entries` are NOT in rank order,
 * so the order comes from `playoffSeed`, ESPN's own tiebroken seed, and is never
 * re-derived from win percentage.
 *
 * The body carries no update time. `providerTimestamp` is the HTTP `Date` of
 * ESPN's response: when ESPN answered, not when a record last changed.
 * `fetchedAt` is the last successful refresh. A failed refresh stores nothing,
 * so neither moves. No freshness label is stored: readers derive it from these
 * timestamps with `viewStandings`, so a cached response cannot stay "current".
 *
 * All-or-nothing: one missing, duplicated or unmapped franchise, or one missing
 * W–L value, rejects the document. A record is never filled with zero.
 */

import { DIVISIONS, DIVISION_ORDER } from './divisions'
import { MATCHUP_OPPONENTS } from './matchupOpponents'

export const STANDINGS_URL = 'https://site.web.api.espn.com/apis/v2/sports/basketball/nba/standings'
/** The route's ISR window: the one refresh interval. */
export const STANDINGS_REVALIDATE_SECONDS = 300
/** Longest a browser waits for the route: past the route's own 8s read of ESPN. */
export const STANDINGS_TIMEOUT_MS = 12_000
/** Three route windows, so one failed or unvisited refresh is not stale. */
export const STANDINGS_STALE_AFTER_MS = 15 * 60_000
const REGULAR_SEASON = 2
const TEAMS_PER_CONFERENCE = 15

export type Conference = 'East' | 'West'

export interface TeamStanding {
  espnTeamId: string
  abbreviation: string
  name: string
  conference: Conference
  wins: number
  losses: number
  /** wins / games. Null before a first game: 0–0 has no percentage. */
  winPct: number | null
  /** ESPN's seed. Null for the conference if its seeds are not a clean 1–15. */
  conferenceRank: number | null
  /**
   * Games behind the conference leader, as ESPN computes it. 0 for the leader.
   * Half-games are real (10.5), so this is not an integer.
   */
  gamesBehind: number | null
  /**
   * The current run, signed: 3 is three won in a row, -2 is two lost. Never 0 —
   * a team with no run has no streak, and ESPN omits the stat.
   */
  streak: number | null
  /** The last ten completed games. Fewer than ten early in the season. */
  lastTen: { wins: number; losses: number } | null
  /** ESPN's default team mark. Null if the payload carries none. */
  logo: string | null
}

export interface StandingsSnapshot {
  status: 'ok'
  season: number
  seasonLabel: string | null
  providerTimestamp: string | null
  fetchedAt: string
  /** Conference, then provider rank. Provider order if ranks are unverified. */
  teams: TeamStanding[]
}

export type StandingsFailure = 'provider_failure' | 'empty_response' | 'invalid_response' | 'season_mismatch'
export type ParsedStandings = StandingsSnapshot | { status: 'rejected'; reason: StandingsFailure; detail: string }

export type StandingsFreshness = 'current' | 'stale' | 'unavailable'
export interface StandingsView {
  freshness: StandingsFreshness
  snapshot: StandingsSnapshot | null
}

const record = (value: unknown): Record<string, unknown> | null =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : null
const reject = (reason: StandingsFailure, detail: string): ParsedStandings => ({ status: 'rejected', reason, detail })
const count = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null

/**
 * The three presentation stats below are OPTIONAL, unlike W–L.
 *
 * They are read the same way the record is — from ESPN, never computed here —
 * but a missing or malformed one yields null and the cell reads `—`. The
 * all-or-nothing rule exists so a team cannot appear with a record it does not
 * have; it would be the wrong trade for a streak, where rejecting the document
 * blanks all thirty teams over one cosmetic field. A present-but-wrong value is
 * still refused: each is range-checked, and the two that ESPN also prints as
 * text are checked against that text.
 */

/** Games behind: 0 or more, halves allowed. ESPN prints the leader's as `-`. */
const behind = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0 && value * 2 === Math.round(value * 2)
    ? value : null

/**
 * The run, signed. ESPN gives the magnitude with a sign in `value` and the same
 * run as `W3`/`L2` in `displayValue`; disagreement means one of them is not what
 * this reads, so neither is used.
 */
function runOf(stat: Record<string, unknown> | undefined): number | null {
  const value = stat?.value
  if (typeof value !== 'number' || !Number.isInteger(value) || value === 0) return null
  const shown = stat?.displayValue
  if (typeof shown === 'string' && shown !== `${value > 0 ? 'W' : 'L'}${Math.abs(value)}`) return null
  return value
}

/** `8-2` from ESPN's own text. At most ten games, since that is what it counts. */
function lastTenOf(stat: Record<string, unknown> | undefined): { wins: number; losses: number } | null {
  const shown = stat?.displayValue
  if (typeof shown !== 'string') return null
  const match = /^(\d{1,2})-(\d{1,2})$/.exec(shown)
  if (!match) return null
  const wins = Number(match[1])
  const losses = Number(match[2])
  return wins + losses >= 1 && wins + losses <= 10 ? { wins, losses } : null
}

/** ESPN's default mark, on the host next.config.js already allows. */
function logoOf(team: Record<string, unknown> | null): string | null {
  for (const raw of Array.isArray(team?.logos) ? team.logos : []) {
    const logo = record(raw)
    const href = logo?.href
    const rel = Array.isArray(logo?.rel) ? logo.rel : []
    if (typeof href === 'string' && rel.includes('default') && href.startsWith('https://a.espncdn.com/')) return href
  }
  return null
}

/** ESPN's end-year label, rolling in July. Mirrors `current_season` in backend/services/espn/client.py. */
export function currentSeason(now: Date): number {
  return now.getUTCMonth() >= 6 ? now.getUTCFullYear() + 1 : now.getUTCFullYear()
}

export function standingsUrl(season: number): string {
  return `${STANDINGS_URL}?season=${season}&seasontype=${REGULAR_SEASON}&level=2`
}

const CONFERENCE_OF = (abbreviation: string): Conference | null => {
  const division = DIVISIONS[abbreviation]
  const group = DIVISION_ORDER.find(c => c.divisions.includes(division))
  return group ? group.short as Conference : null
}

/** Pure. See the module comment for what is rejected. */
export function parseStandings(payload: unknown, context: {
  season: number; fetchedAt: string; providerTimestamp: string | null
}): ParsedStandings {
  const root = record(payload)
  if (!root) return reject('invalid_response', 'not an object')
  if (!Array.isArray(root.children)) return reject('invalid_response', 'no conference list')
  if (!root.children.length) return reject('empty_response', 'no conferences')
  const seasonBlock = record(root.season)
  if (seasonBlock?.year !== context.season) return reject('season_mismatch', `root season ${String(seasonBlock?.year)}, expected ${context.season}`)

  const seen = new Set<string>()
  const teams: TeamStanding[] = []
  let entriesSeen = 0
  for (const raw of root.children) {
    const group = record(raw)
    const standings = record(group?.standings)
    const conference = group?.abbreviation
    if (conference !== 'East' && conference !== 'West') return reject('invalid_response', `unknown conference ${String(conference)}`)
    if (standings?.season !== context.season) return reject('season_mismatch', `${conference} season ${String(standings?.season)}`)
    if (standings.seasonType !== REGULAR_SEASON) return reject('season_mismatch', `${conference} season type ${String(standings.seasonType)}`)
    if (!Array.isArray(standings.entries)) return reject('invalid_response', `${conference} has no entries`)
    entriesSeen += standings.entries.length

    const members: Array<TeamStanding & { seed: number | null }> = []
    for (const rawEntry of standings.entries) {
      const entry = record(rawEntry)
      const team = record(entry?.team)
      const id = String(team?.id ?? '')
      const known = MATCHUP_OPPONENTS.find(t => t.espnId === id)
      if (!known || team?.abbreviation !== known.abbreviation) return reject('invalid_response', `unmapped team ${id}/${String(team?.abbreviation)}`)
      if (seen.has(id)) return reject('invalid_response', `duplicate team ${known.abbreviation}`)
      seen.add(id)
      if (CONFERENCE_OF(known.abbreviation) !== conference) return reject('invalid_response', `${known.abbreviation} listed in ${conference}`)

      const stats = new Map<string, Record<string, unknown>>()
      for (const stat of Array.isArray(entry?.stats) ? entry.stats : []) {
        const row = record(stat)
        if (typeof row?.name === 'string') stats.set(row.name, row)
      }
      const wins = count(stats.get('wins')?.value)
      const losses = count(stats.get('losses')?.value)
      if (wins === null || losses === null) return reject('invalid_response', `${known.abbreviation} has no W–L`)
      const summary = stats.get('overall')?.summary
      if (typeof summary === 'string' && summary !== `${wins}-${losses}`) return reject('invalid_response', `${known.abbreviation} ${wins}-${losses} disagrees with ${summary}`)
      const games = wins + losses
      const winPct = games ? wins / games : null
      const published = stats.get('winPercent')?.value
      if (winPct !== null && typeof published === 'number' && Math.abs(published - winPct) > 0.001) return reject('invalid_response', `${known.abbreviation} win percentage ${published}`)
      members.push({
        espnTeamId: known.espnId, abbreviation: known.abbreviation, name: known.name, conference,
        wins, losses, winPct, conferenceRank: null, seed: count(stats.get('playoffSeed')?.value),
        gamesBehind: behind(stats.get('gamesBehind')?.value),
        streak: runOf(stats.get('streak')),
        // ESPN names this one in prose, not camelCase, unlike every stat above.
        lastTen: lastTenOf(stats.get('Last Ten Games')),
        logo: logoOf(team),
      })
    }

    const seeds = new Set(members.map(m => m.seed))
    const verified = members.length === TEAMS_PER_CONFERENCE && seeds.size === TEAMS_PER_CONFERENCE &&
      members.every(m => m.seed !== null && m.seed >= 1 && m.seed <= TEAMS_PER_CONFERENCE)
    if (verified) members.sort((a, b) => a.seed! - b.seed!)
    for (const { seed, ...member } of members) teams.push({ ...member, conferenceRank: verified ? seed : null })
  }
  if (!entriesSeen) return reject('empty_response', 'conferences have no entries')
  if (teams.length !== MATCHUP_OPPONENTS.length) return reject('invalid_response', `${teams.length} of ${MATCHUP_OPPONENTS.length} teams`)
  teams.sort((a, b) => a.conference === b.conference ? 0 : a.conference === 'East' ? -1 : 1)

  return {
    status: 'ok', season: context.season,
    seasonLabel: typeof seasonBlock.displayName === 'string' ? seasonBlock.displayName : null,
    providerTimestamp: context.providerTimestamp, fetchedAt: context.fetchedAt, teams,
  }
}

/** Fetch and parse. A provider failure is reported, distinct from an empty success. */
export async function fetchStandings(now: Date = new Date()): Promise<ParsedStandings> {
  const season = currentSeason(now)
  try {
    const response = await fetch(standingsUrl(season), {
      headers: { Accept: 'application/json' },
      /* The route's ISR window is the only clock. A second cache here could hand
         a regeneration an older answer. force-static keeps this from making the
         route dynamic; the build output must keep showing a 5m revalidate. */
      cache: 'no-store',
      signal: AbortSignal.timeout(8_000),
    })
    if (!response.ok) return reject('provider_failure', `HTTP ${response.status}`)
    const date = Date.parse(response.headers.get('date') ?? '')
    return parseStandings(await response.json(), {
      season, fetchedAt: now.toISOString(),
      providerTimestamp: Number.isFinite(date) ? new Date(date).toISOString() : null,
    })
  } catch (error) {
    return reject('provider_failure', error instanceof Error ? error.message : 'request failed')
  }
}

/**
 * What a reader may say about a snapshot at `now`. Age runs from the older
 * timestamp, the conservative choice if the two ever disagree.
 * Another season's snapshot is unavailable, never merely stale.
 */
export function viewStandings(snapshot: StandingsSnapshot | null, now: Date): StandingsView {
  if (!snapshot || snapshot.season !== currentSeason(now)) return { freshness: 'unavailable', snapshot: null }
  const stamps = [snapshot.fetchedAt, snapshot.providerTimestamp].map(s => Date.parse(s ?? '')).filter(Number.isFinite)
  if (!stamps.length) return { freshness: 'stale', snapshot }
  return { freshness: now.getTime() - Math.min(...stamps) > STANDINGS_STALE_AFTER_MS ? 'stale' : 'current', snapshot }
}

/** Read the route. On any failure the previous snapshot stands, and ageing labels it. */
export async function loadStandings(previous: StandingsSnapshot | null, signal?: AbortSignal): Promise<StandingsSnapshot | null> {
  // A request that hangs is a failed one. `AbortSignal.any` is too new to lean on.
  const request = new AbortController()
  const abort = () => request.abort()
  const timer = setTimeout(abort, STANDINGS_TIMEOUT_MS)
  signal?.addEventListener('abort', abort)
  if (signal?.aborted) abort()
  try {
    /* `no-cache` revalidates with the route's cache, so a recheck cannot be
       answered from the browser's own copy. It costs ESPN nothing. */
    const response = await fetch('/api/v1/standings', { cache: 'no-cache', headers: { Accept: 'application/json' }, signal: request.signal })
    if (!response.ok) return previous
    const body = await response.json()
    return record(body)?.status === 'ok' && Array.isArray(body.teams) ? body as StandingsSnapshot : previous
  } catch {
    return previous
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', abort)
  }
}

/**
 * By ESPN abbreviation. The artifacts' `team_id` is the warehouse's own number
 * (PHX is 24 there, 21 at ESPN), so it must never be matched to `espnTeamId`.
 */
/** In the reader's own time zone. For browser rendering, after a read. */
export const retrievedLabel = (iso: string): string => new Date(iso).toLocaleString(undefined, {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
})

export function standingFor(snapshot: StandingsSnapshot | null, abbreviation: string): TeamStanding | null {
  return snapshot?.teams.find(t => t.abbreviation === abbreviation) ?? null
}
