/** The verified franchise table. No file access, so a client island or static route can use it. */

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
