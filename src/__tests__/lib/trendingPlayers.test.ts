/** Synthetic roster and history; never published. */
import type { PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { RosterIndex } from '@/lib/courtgeekRosterIndex'
import { selectTrendingPlayers } from '@/lib/trendingPlayers'

const series = (before: number, after: number, k = 5) => [...Array(k).fill(before), ...Array(k).fill(after)] as number[]
function fixture(rows: Array<[string, string, string, number[]]>) {
  const roster: RosterIndex = { season: 2027, retrievedAt: '2026-11-29T00:00:00Z',
    players: rows.map(([id, name, team]) => ({ id, name, team, position: 'G' })) }
  const history = { players: Object.fromEntries(rows.map(([id, , , pts]) => [`espn:${id}`, {
    observations: pts.map((value, i) => ({ pts: value, reb: 3, ast: 3, minutes: 20, date_utc: new Date(Date.UTC(2026, 9, 20 + i, 23)).toISOString() })),
  }])) } as unknown as PlayerHistoryArtifact
  return { roster, history }
}
const rows: Array<[string, string, string, number[]]> = [
  ['1', 'Big Riser', 'BOS', series(5, 15)],
  ['2', 'Zed Tie', 'BOS', series(10, 16)],
  ['3', 'Abe Tie', 'NY', series(10, 16)],
  ['4', 'Long Tie', 'NY', series(10, 16, 6)],
  ['5', 'High Tie', 'NY', series(20, 26)],
  ['6', 'Faller', 'BOS', series(20, 12)],
  ['7', 'Small Faller', 'NY', series(9, 7)],
  ['8', 'Steady', 'NY', series(9, 10)],
  ['9', 'Newcomer', 'BOS', [40, 40]],
  ['10', 'Elsewhere', 'LAL', series(0, 30)],
]
const teams = new Set(['BOS', 'NY'])
const ids = (list: Array<{ athleteId: string }>) => list.map((p) => p.athleteId)

test('ranks each direction by change, then window, recent average, name and id', () => {
  const { roster, history } = fixture(rows)
  const { pts } = selectTrendingPlayers(teams, roster, history)
  expect(ids(pts.improving)).toEqual(['1', '4', '5', '3', '2'])
  expect(ids(pts.declining)).toEqual(['6', '7'])
  expect(pts).toMatchObject({ listed: 9, eligible: 8, counts: { improving: 5, stable: 1, declining: 2 } })
  expect(pts.improving[0]).toMatchObject({ change: 10, recentAverage: 15, previousAverage: 5, window: 5, team: 'BOS' })
  expect(pts.improving[0].values).toHaveLength(10)
  expect(pts.improving[0].lastPlayed).toBe('2026-10-29T23:00:00.000Z')
})

test('the order does not depend on how the roster or history is ordered', () => {
  const { roster, history } = fixture(rows)
  const reversed = fixture([...rows].reverse())
  expect(selectTrendingPlayers(teams, reversed.roster, reversed.history)).toEqual(selectTrendingPlayers(teams, roster, history))
  const twins = fixture([['b', 'Same Name', 'BOS', series(1, 9)], ['a', 'Same Name', 'BOS', series(1, 9)]])
  expect(ids(selectTrendingPlayers(teams, twins.roster, twins.history).pts.improving)).toEqual(['a', 'b'])
})

test('lists a limited number while counting everyone who qualifies', () => {
  const { roster, history } = fixture(rows)
  const { pts } = selectTrendingPlayers(teams, roster, history, 2)
  expect(ids(pts.improving)).toEqual(['1', '4'])
  expect(pts.counts.improving).toBe(5)
})

test('each statistic is judged on its own', () => {
  const { roster, history } = fixture(rows)
  const { reb, ast } = selectTrendingPlayers(teams, roster, history)
  for (const stat of [reb, ast]) expect(stat).toMatchObject({ eligible: 8, counts: { improving: 0, stable: 8, declining: 0 }, improving: [], declining: [] })
})

test('short history, no history and no publication give empty lists, never filled rows', () => {
  const { roster, history } = fixture([['9', 'Newcomer', 'BOS', [40, 40]], ['11', 'Unseen', 'BOS', []]])
  expect(selectTrendingPlayers(teams, roster, history).pts).toEqual({ listed: 2, eligible: 0, counts: { improving: 0, stable: 0, declining: 0 }, improving: [], declining: [] })
  expect(selectTrendingPlayers(teams, roster, null).pts).toMatchObject({ listed: 2, eligible: 0 })
  expect(selectTrendingPlayers(teams, null, history).pts).toMatchObject({ listed: 0, eligible: 0 })
})

test('a large but erratic change is counted as no clear trend and never listed', () => {
  const { roster, history } = fixture([
    ['1', 'Erratic', 'BOS', [0, 20, 0, 20, 0, 30, 2, 28, 4, 26]],
    ['2', 'Clear', 'BOS', series(8, 14)],
  ])
  const { pts } = selectTrendingPlayers(teams, roster, history)
  expect(ids(pts.improving)).toEqual(['2'])
  expect(pts).toMatchObject({ eligible: 2, counts: { improving: 1, stable: 1, declining: 0 }, declining: [] })
})
