import { getPowerRatings } from '@/lib/artifacts'
import { getSeason } from '@/lib/history'
import { teamPerformance } from '@/lib/teamPerformance'

const row = { team_id: 2, played: 4, wins: 3, losses: 1, points_for: 450, points_against: 430, home_wins: 2, home_losses: 0, away_wins: 1, away_losses: 1 }
const game = (date: string, type = 2, home_id = 2) => ({ date, type, home_id, away_id: 9 })
const file = (over: object = {}): any => ({ standings: [{ ...row, ...over }],
  games: [game('2026-11-01T00:00:00Z'), game('2026-11-05T00:00:00Z'), game('2026-11-09T00:00:00Z', 1), game('2026-11-08T00:00:00Z', 2, 7)] })

test('per-game averages and splits come from the published row; the date from the latest regular-season game', () => {
  expect(teamPerformance(file(), 2)).toEqual({ games: 4, wins: 3, losses: 1, pointsFor: 112.5, pointsAgainst: 107.5, margin: 5,
    home: { wins: 2, losses: 0 }, away: { wins: 1, losses: 1 }, through: '2026-11-05T00:00:00Z' })
})

test.each([
  ['no archive', null, 2], ['unknown team', file(), 3], ['no games', file({ played: 0, wins: 0, losses: 0 }), 2],
  ['inconsistent record', file({ wins: 4 }), 2], ['missing points', file({ points_for: undefined }), 2],
])('%s reads as unpublished, never as zeros', (_, input, id) => {
  expect(teamPerformance(input as any, id as number)).toBeNull()
})

test('every published team row for this season is usable', () => {
  const season = getSeason(2027)!
  for (const team of getPowerRatings()!.teams) {
    const result = teamPerformance(season, team.team_id)
    expect(result?.games).toBe(result!.wins + result!.losses)
    expect(result!.home.wins + result!.away.wins).toBe(result!.wins)
  }
})
