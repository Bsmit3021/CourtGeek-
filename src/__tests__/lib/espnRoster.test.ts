import { parseRoster, rosterPlayerHref } from '@/lib/espnRoster'
import { selectedGameContext, selectedGameHref } from '@/lib/selectedGame'

const athlete = (id: unknown, displayName: unknown, position?: unknown) => ({ id, displayName, position })
const roster = (athletes: unknown, teamId: unknown = 2) => ({ team: { id: teamId }, athletes, timestamp: '2026-11-06T00:12:38Z', season: { displayName: '2026-27' } })

test('reads stable ids, names, positions and freshness, sorted by name', () => {
  expect(parseRoster(roster([athlete('20', 'Zed', { abbreviation: 'C' }), athlete(10, 'Abe')]), '2')).toEqual({
    status: 'available', retrievedAt: '2026-11-06T00:12:38Z', season: '2026-27',
    players: [{ id: '10', name: 'Abe', position: null }, { id: '20', name: 'Zed', position: 'C' }],
  })
})
test('drops unusable and duplicate athletes rather than inventing them', () => {
  const parsed = parseRoster(roster([athlete(null, 'No Id'), athlete('1', ''), athlete('5', 'Kept'), athlete('5', 'Kept')]), '2')
  expect(parsed.status === 'available' && parsed.players.map(p => p.id)).toEqual(['5'])
})
test.each([
  ['another team', roster([athlete('1', 'A')], 13)],
  ['no athletes', roster([])],
  ['only bad athletes', roster([athlete('x', 'A')])],
  ['wrong shape', roster('nope')],
  ['nothing', null],
])('%s is unavailable', (_, payload) => {
  expect(parseRoster(payload, '2')).toEqual({ status: 'unavailable' })
})
test('builds the player link', () => {
  expect(rosterPlayerHref('3064440', 'BOS', '401900001')).toBe('/players/espn/3064440?vs=BOS&from=401900001')
})

describe('selected game', () => {
  const side = (abbreviation: string) => ({ abbreviation })
  test('final from the archive, not final from the forecast, null when unknown', () => {
    expect(selectedGameContext('1', { away: 'NY', home: 'BOS' }, null)).toEqual({ id: '1', status: 'final', label: 'NY at BOS', teams: ['NY', 'BOS'] })
    expect(selectedGameContext('1', null, { away: side('NY'), home: side('BOS') })?.status).toBe('not_final')
    expect(selectedGameContext('1', null, null)).toBeNull()
  })
  test('the way back reopens the side facing the opponent', () => {
    const game = selectedGameContext('1', { away: 'NY', home: 'BOS' }, null)!
    expect(selectedGameHref(game, 'BOS')).toBe('/games/1#roster-NY')
    expect(selectedGameHref(game, 'NY')).toBe('/games/1#roster-BOS')
    expect(selectedGameHref(game, 'LAL')).toBe('/games/1#team-rosters')
  })
})
