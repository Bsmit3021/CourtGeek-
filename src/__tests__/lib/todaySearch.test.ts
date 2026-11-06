import { searchTodayIndex, SEARCH_RESULT_LIMIT } from '@/lib/todaySearch'

const players = [
  { id: '3975', name: 'Stephen Curry', shortName: 'S. Curry', lastTeam: 'GS' },
  { id: '3112335', name: 'Nikola Jokić', shortName: 'N. Jokić', lastTeam: 'DEN' },
  { id: '1', name: 'Bostonian Example', shortName: null, lastTeam: null },
]
const search = (q: string) => searchTodayIndex(q, players)

test.each([
  ['curry', '/players/espn/3975'], ['STEPH', '/players/espn/3975'], ['s. curry', '/players/espn/3975'], ['jokic', '/players/espn/3112335'],
])('player %s', (query, href) => {
  expect(search(query)[0]).toMatchObject({ kind: 'player', href })
})
test.each([
  ['knicks', 'NY'], ['NYK', 'NY'], ['ny', 'NY'], ['gsw', 'GS'], ['golden', 'GS'], ['uta', 'UTAH'], ['trail', 'POR'],
])('team %s', (query, abbr) => {
  expect(search(query)[0]).toMatchObject({ kind: 'team', href: `/teams/${abbr}` })
})
test('a team outranks an equally good player match, and the kinds are distinct', () => {
  const [first, second] = search('bos')
  expect(first).toMatchObject({ kind: 'team', label: 'Boston Celtics' })
  expect(second).toMatchObject({ kind: 'player', detail: 'Team unavailable' })
})
test('abbreviations do not match mid-string', () => {
  expect(search('ny').map(r => r.label)).not.toContain('Bostonian Example')
})
test('empty and unmatched queries return nothing; results are bounded', () => {
  expect(search('   ')).toEqual([])
  expect(search('zzzz')).toEqual([])
  expect(search('a').length).toBe(SEARCH_RESULT_LIMIT)
})
