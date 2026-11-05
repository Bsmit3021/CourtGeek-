/**
 * Reading CourtGeek's published opponent matchups (FR-05).
 *
 * Reads the ONE opponent file a page asks for, on the server, and hands the
 * page one player's rows, so the other files and players never reach the
 * browser. Same discipline as `courtgeekPlayerHistory.ts`: nothing here queries or
 * aggregates, `null` stays `null`, `0` stays `0`, and DNPs are excluded by the
 * publisher (`backend/scripts/build_player_matchups.py`).
 *
 * A player absent from a file means no played meeting is RECORDED within the
 * covered seasons. It is not proof that the two have never met.
 */

import fs from 'node:fs'
import path from 'node:path'
import { providerId, type AthleteIdentity } from './athleteIdentity'

const MATCHUPS_DIR = path.join(process.cwd(), 'backend', 'data', 'courtgeek', 'player_matchups')
const SCHEMA_VERSION = 1

/** The thirty franchises: the abbreviation, ESPN id and name each artifact declares. */
export const MATCHUP_OPPONENTS = [
  { abbreviation: 'ATL', espnId: '1', name: 'Atlanta Hawks' },
  { abbreviation: 'BKN', espnId: '17', name: 'Brooklyn Nets' },
  { abbreviation: 'BOS', espnId: '2', name: 'Boston Celtics' },
  { abbreviation: 'CHA', espnId: '30', name: 'Charlotte Hornets' },
  { abbreviation: 'CHI', espnId: '4', name: 'Chicago Bulls' },
  { abbreviation: 'CLE', espnId: '5', name: 'Cleveland Cavaliers' },
  { abbreviation: 'DAL', espnId: '6', name: 'Dallas Mavericks' },
  { abbreviation: 'DEN', espnId: '7', name: 'Denver Nuggets' },
  { abbreviation: 'DET', espnId: '8', name: 'Detroit Pistons' },
  { abbreviation: 'GS', espnId: '9', name: 'Golden State Warriors' },
  { abbreviation: 'HOU', espnId: '10', name: 'Houston Rockets' },
  { abbreviation: 'IND', espnId: '11', name: 'Indiana Pacers' },
  { abbreviation: 'LAC', espnId: '12', name: 'LA Clippers' },
  { abbreviation: 'LAL', espnId: '13', name: 'Los Angeles Lakers' },
  { abbreviation: 'MEM', espnId: '29', name: 'Memphis Grizzlies' },
  { abbreviation: 'MIA', espnId: '14', name: 'Miami Heat' },
  { abbreviation: 'MIL', espnId: '15', name: 'Milwaukee Bucks' },
  { abbreviation: 'MIN', espnId: '16', name: 'Minnesota Timberwolves' },
  { abbreviation: 'NO', espnId: '3', name: 'New Orleans Pelicans' },
  { abbreviation: 'NY', espnId: '18', name: 'New York Knicks' },
  { abbreviation: 'OKC', espnId: '25', name: 'Oklahoma City Thunder' },
  { abbreviation: 'ORL', espnId: '19', name: 'Orlando Magic' },
  { abbreviation: 'PHI', espnId: '20', name: 'Philadelphia 76ers' },
  { abbreviation: 'PHX', espnId: '21', name: 'Phoenix Suns' },
  { abbreviation: 'POR', espnId: '22', name: 'Portland Trail Blazers' },
  { abbreviation: 'SA', espnId: '24', name: 'San Antonio Spurs' },
  { abbreviation: 'SAC', espnId: '23', name: 'Sacramento Kings' },
  { abbreviation: 'TOR', espnId: '28', name: 'Toronto Raptors' },
  { abbreviation: 'UTAH', espnId: '26', name: 'Utah Jazz' },
  { abbreviation: 'WSH', espnId: '27', name: 'Washington Wizards' },
] as const

export type MatchupOpponent = (typeof MATCHUP_OPPONENTS)[number]

/**
 * Common NBA codes where they differ from ESPN's. ESPN's stay canonical: they
 * are what the artifacts declare, the selector submits and URLs carry.
 */
export const OPPONENT_ALIASES: Readonly<Record<string, MatchupOpponent['abbreviation']>> = {
  GSW: 'GS', NOP: 'NO', NYK: 'NY', SAS: 'SA', UTA: 'UTAH', WAS: 'WSH',
}

export function opponentByAbbreviation(value: unknown): MatchupOpponent | null {
  if (typeof value !== 'string') return null
  const upper = value.toUpperCase()
  const code = Object.hasOwn(OPPONENT_ALIASES, upper) ? OPPONENT_ALIASES[upper] : upper
  return MATCHUP_OPPONENTS.find(team => team.abbreviation === code) ?? null
}

export function teamAbbreviationForEspnId(espnId: string): string | null {
  return MATCHUP_OPPONENTS.find(team => team.espnId === espnId)?.abbreviation ?? null
}

export interface MatchupObservation {
  game_id: string
  date_utc: string
  season: number
  season_type: number
  team_espn_id: string
  minutes: number | null
  pts: number | null
  reb: number | null
  ast: number | null
  source_hash: string
}

export interface MatchupCoverage {
  seasons: number[]
  currentSeason: number
  currentSeasonInProgress: boolean
  unavailableGames: number
  identityOmissions: number
  pendingGames: number
}

export type MatchupView =
  | { status: 'observed'; opponent: MatchupOpponent; playerName: string | null; meetings: number; observations: MatchupObservation[]; coverage: MatchupCoverage; generatedAt: string }
  | { status: 'no_recorded_meetings'; opponent: MatchupOpponent; coverage: MatchupCoverage; generatedAt: string }
  | { status: 'artifact_unavailable'; opponent: MatchupOpponent }

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const isStat = (value: unknown): value is number | null =>
  value === null || (typeof value === 'number' && Number.isFinite(value))
const isInt = (value: unknown): value is number => Number.isInteger(value)

/** One positional row, read through the header the artifact itself declares. */
function decode(row: unknown, fields: string[]): MatchupObservation | null {
  if (!Array.isArray(row) || row.length !== fields.length) return null
  const o = Object.fromEntries(fields.map((field, i) => [field, row[i]]))
  const valid =
    typeof o.game_id === 'string' && typeof o.date_utc === 'string' &&
    Number.isFinite(Date.parse(o.date_utc)) && isInt(o.season) && isInt(o.season_type) &&
    typeof o.team_espn_id === 'string' && typeof o.source_hash === 'string' &&
    isStat(o.minutes) && isStat(o.pts) && isStat(o.reb) && isStat(o.ast)
  return valid ? (o as unknown as MatchupObservation) : null
}

const FIELDS = ['game_id', 'date_utc', 'season', 'season_type', 'team_espn_id', 'minutes', 'pts', 'reb', 'ast', 'source_hash']

/** Pure: anything short of the published contract is `artifact_unavailable`. */
export function selectMatchup(raw: unknown, identity: AthleteIdentity, opponent: MatchupOpponent): MatchupView {
  const unavailable: MatchupView = { status: 'artifact_unavailable', opponent }
  const id = providerId(identity.id)
  if (identity.provider !== 'espn' || !id || !isRecord(raw)) return unavailable
  const { coverage, players, observation_fields: fields, seasons } = raw
  if (
    raw.schema_version !== SCHEMA_VERSION || raw.basis !== 'observed' || raw.source !== 'espn' ||
    typeof raw.generated_at !== 'string' || !isRecord(raw.opponent) ||
    raw.opponent.espn_id !== opponent.espnId || raw.opponent.abbreviation !== opponent.abbreviation ||
    !isRecord(players) || !isRecord(coverage) || !isRecord(coverage.seasons) ||
    !Array.isArray(fields) || !FIELDS.every(field => fields.includes(field)) ||
    !fields.every(field => typeof field === 'string') ||
    !Array.isArray(seasons) || !seasons.every(isInt) || !isInt(raw.current_season) ||
    !Array.isArray(coverage.unavailable_games) || !Array.isArray(coverage.identity_omissions) ||
    !Array.isArray(coverage.pending_games)
  ) return unavailable

  const current = coverage.seasons[String(raw.current_season)]
  const summary: MatchupCoverage = {
    seasons: seasons as number[],
    currentSeason: raw.current_season as number,
    currentSeasonInProgress: isRecord(current) && current.in_progress === true,
    unavailableGames: coverage.unavailable_games.length,
    identityOmissions: coverage.identity_omissions.length,
    pendingGames: coverage.pending_games.length,
  }
  const generatedAt = raw.generated_at as string
  const entry = players[`espn:${id}`]
  if (entry === undefined) return { status: 'no_recorded_meetings', opponent, coverage: summary, generatedAt }
  if (!isRecord(entry) || !isInt(entry.meetings) || !Array.isArray(entry.observations)) return unavailable

  const observations = entry.observations.map(row => decode(row, fields as string[]))
  if (
    !observations.length || observations.length > 3 || entry.meetings < observations.length ||
    observations.some(o => o === null)
  ) return unavailable
  return {
    status: 'observed', opponent, meetings: entry.meetings,
    playerName: typeof entry.name === 'string' && entry.name.trim() ? entry.name : null,
    observations: observations as MatchupObservation[], coverage: summary, generatedAt,
  }
}

/** Reads one opponent's file only. A bad file affects this section, not the page. */
export function getMatchupView(identity: AthleteIdentity, opponent: MatchupOpponent, dir = MATCHUPS_DIR): MatchupView {
  let raw: unknown = null
  try {
    raw = JSON.parse(fs.readFileSync(path.join(dir, `${opponent.espnId}.json`), 'utf8'))
  } catch {
    raw = null
  }
  return selectMatchup(raw, identity, opponent)
}

export type OpponentBasis = 'requested' | 'next_scheduled' | 'recent_opponent' | 'initial'

export interface OpponentSelection {
  opponent: MatchupOpponent
  basis: OpponentBasis
  /** The player's team that the default was worked out from. */
  team: string | null
  /** A `?vs=` value that is not a known abbreviation, for the page to disclose. */
  rejected: string | null
}

export interface OpponentEvidence {
  /** The latest game in the published current-season history, if any. */
  latest: { team_abbreviation: string | null; opponent_abbreviation: string | null } | null
  schedule: ReadonlyArray<{ date_utc: string; home: { abbreviation: string }; away: { abbreviation: string } }> | null
  now: Date
}

/**
 * `?vs=`, else the next game of the team in the player's latest recorded game,
 * else that game's opponent, else a labeled first entry. Matchup history is
 * never consulted, so its order cannot pass as a schedule.
 */
export function selectOpponent(requested: unknown, { latest, schedule, now }: OpponentEvidence): OpponentSelection {
  const value = Array.isArray(requested) ? requested[0] : requested
  const asked = opponentByAbbreviation(value)
  const team = latest?.team_abbreviation ?? null
  if (asked) return { opponent: asked, basis: 'requested', team, rejected: null }
  const rejected = typeof value === 'string' && value ? value.slice(0, 12) : null

  if (team && opponentByAbbreviation(team)) {
    const next = (schedule ?? [])
      .filter(game => Date.parse(game.date_utc) > now.getTime() && (game.home.abbreviation === team || game.away.abbreviation === team))
      .sort((a, b) => Date.parse(a.date_utc) - Date.parse(b.date_utc))[0]
    const opponent = next && opponentByAbbreviation(next.home.abbreviation === team ? next.away.abbreviation : next.home.abbreviation)
    if (opponent) return { opponent, basis: 'next_scheduled', team, rejected }
  }
  const recent = opponentByAbbreviation(latest?.opponent_abbreviation)
  if (recent) return { opponent: recent, basis: 'recent_opponent', team, rejected }
  return { opponent: MATCHUP_OPPONENTS[0], basis: 'initial', team: null, rejected }
}
