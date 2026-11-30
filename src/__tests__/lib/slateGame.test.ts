import { getGameForecasts, groupByWeek } from '@/lib/artifacts'
import { toSlateGames } from '@/lib/slateGame'

const published = getGameForecasts()!.games

test('carries exactly what a card shows, with every published value unchanged', () => {
  const slim = toSlateGames(published)
  expect(slim).toHaveLength(published.length)
  slim.forEach((game, i) => {
    const full = published[i]
    expect(Object.keys(game).sort()).toEqual(['away', 'date_utc', 'game_id', 'home', 'p_away', 'p_home'])
    expect(game).toMatchObject({ game_id: full.game_id, date_utc: full.date_utc, p_home: full.p_home, p_away: full.p_away })
    for (const side of ['home', 'away'] as const) {
      expect(game[side]).toEqual({ abbreviation: full[side].abbreviation, name: full[side].name, logo: full[side].logo })
    }
  })
})

test('sends each team once and the calendar refers to the same games', () => {
  const slim = toSlateGames(published)
  expect(new Set(slim.flatMap((g) => [g.home, g.away])).size).toBe(30)
  const weekly = groupByWeek(slim).flatMap((week) => week.days.flatMap(([, games]) => games))
  expect(weekly).toHaveLength(slim.length)
  expect(weekly.every((game) => slim.includes(game))).toBe(true)
})
