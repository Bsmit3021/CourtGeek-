import type { GameForecast } from './artifacts'
import type { ArchiveGame } from './history'
import { easternDay } from './courtside'

/** Only this team's published display fields cross the client boundary. */
export type TeamScheduleGame = TeamScheduledGame | TeamFinalGame

export interface TeamFinalGame {
  id: string
  date: string
  day: string
  home: boolean
  neutral: boolean
  opponent: { name: string; abbreviation: string; logo: string | null }
  venue: string | null
  /** A published final from the season archive. */
  result: { teamScore: number; opponentScore: number; overtime: number }
}

export interface TeamScheduledGame {
  result: null
  id: string
  date: string
  day: string
  home: boolean
  neutral: boolean
  opponent: { name: string; abbreviation: string; logo: string | null }
  venue: string | null
  probability: number
  teamScore: number
  opponentScore: number
  total: number
}

export function teamScheduleGames(games: GameForecast[], teamId: number): TeamScheduledGame[] {
  return games.filter(game => game.home.team_id === teamId || game.away.team_id === teamId)
    .sort((a, b) => Date.parse(a.date_utc) - Date.parse(b.date_utc) || a.game_id.localeCompare(b.game_id))
    .map(game => {
      const home = game.home.team_id === teamId
      const opponent = home ? game.away : game.home
      return {
        result: null, id: game.game_id, date: game.date_utc, day: easternDay(game.date_utc), home,
        neutral: game.neutral_site,
        opponent: { name: opponent.name, abbreviation: opponent.abbreviation, logo: opponent.logo },
        venue: game.venue, probability: home ? game.p_home : game.p_away,
        teamScore: home ? game.exp_home_score : game.exp_away_score,
        opponentScore: home ? game.exp_away_score : game.exp_home_score,
        total: game.exp_total,
      }
    })
}

/** Regular season, playoffs and play-in. Never preseason or All-Star. */
const COUNTED_TYPES = new Set([2, 3, 5])

/**
 * One season for one team: archived finals joined to published forecasts, games
 * still to come first, then results newest first. An archived final outranks a
 * forecast of the same game, and other seasons are excluded.
 */
export function teamSeasonSchedule({ archive, forecasts, teamId, season, opponentMeta }: {
  archive: ArchiveGame[]
  forecasts: GameForecast[]
  teamId: number
  season: number
  opponentMeta: (abbreviation: string) => { name: string; logo: string | null } | undefined
}): TeamScheduleGame[] {
  const finals: TeamFinalGame[] = archive
    .filter(game => game.season === season && COUNTED_TYPES.has(game.type) && (game.home_id === teamId || game.away_id === teamId))
    .sort((a, b) => Date.parse(b.date) - Date.parse(a.date) || a.id.localeCompare(b.id))
    .map(game => {
      const home = game.home_id === teamId
      const abbreviation = home ? game.away : game.home
      const meta = opponentMeta(abbreviation)
      return {
        id: game.id, date: game.date, day: easternDay(game.date), home, neutral: game.neutral, venue: game.venue,
        opponent: { name: meta?.name ?? abbreviation, abbreviation, logo: meta?.logo ?? null },
        result: { teamScore: home ? game.home_score : game.away_score, opponentScore: home ? game.away_score : game.home_score, overtime: game.ot },
      }
    })
  const played = new Set(finals.map(game => game.id))
  return [...teamScheduleGames(forecasts, teamId).filter(game => !played.has(game.id)), ...finals]
}

/**
 * The next game not yet tipped, for opponent context on roster links. Null when
 * none is published, so a caller keeps the profile's own browsing default.
 */
export function nextScheduledGame(games: TeamScheduleGame[], now: number): TeamScheduledGame | null {
  return games.find((game): game is TeamScheduledGame => !game.result && Date.parse(game.date) > now) ?? null
}

export const SCHEDULE_PAGE_SIZE = 6
export type ScheduleVenue = '' | 'home' | 'away' | 'neutral'
export type ScheduleStatus = '' | 'upcoming' | 'results'
export interface ScheduleSelection { month: string; venue: ScheduleVenue; count: number; status?: ScheduleStatus }

export function scheduleSelection(query: URLSearchParams, months: string[], maximum: number): ScheduleSelection {
  const month = query.get('scheduleMonth') ?? ''
  const venue = query.get('scheduleVenue') ?? ''
  const count = Number(query.get('scheduleCount') ?? SCHEDULE_PAGE_SIZE)
  const status = query.get('scheduleStatus')
  return {
    month: months.includes(month) ? month : '',
    venue: venue === 'home' || venue === 'away' || venue === 'neutral' ? venue : '',
    count: Number.isSafeInteger(count) && count >= SCHEDULE_PAGE_SIZE && count % SCHEDULE_PAGE_SIZE === 0
      ? Math.min(count, Math.max(SCHEDULE_PAGE_SIZE, maximum)) : SCHEDULE_PAGE_SIZE,
    ...(status === 'upcoming' || status === 'results' ? { status } : {}),
  }
}

export function scheduleMonthLabel(month: string): string {
  return new Date(`${month}-15T12:00:00Z`).toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' })
}
