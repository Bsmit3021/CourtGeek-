/** @jest-environment node */
import { readFileSync } from 'fs'
import { join } from 'path'
import { getRosterIndex, mergeSearchPlayers, parseRosterIndex, type RosterIndex } from '@/lib/courtgeekRosterIndex'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import { searchTodayIndex } from '@/lib/todaySearch'

const FIELDS = ['athlete_id', 'name', 'team_espn_id', 'team_abbreviation', 'position']
const valid = () => ({
  schema_version: 1, season: 2027, retrieved_at: '2026-11-06T05:00:00Z', fields: FIELDS,
  players: MATCHUP_OPPONENTS.map((t, i) => [String(100 + i), `Player ${i}`, t.espnId, t.abbreviation, i ? 'G' : null]),
})

describe('parseRosterIndex', () => {
  test('accepts a whole snapshot', () => {
    expect(parseRosterIndex(valid())).toMatchObject({ season: 2027, players: expect.arrayContaining([{ id: '100', name: 'Player 0', team: 'ATL', position: null }]) })
  })
  test.each([
    ['null', () => null],
    ['schema', () => ({ ...valid(), schema_version: 2 })],
    ['timestamp', () => ({ ...valid(), retrieved_at: 'soon' })],
    ['missing team', () => ({ ...valid(), players: valid().players.slice(1) })],
    ['duplicate athlete', () => { const v = valid(); v.players[1][0] = v.players[0][0]; return v }],
    ['bad id', () => { const v = valid(); v.players[0][0] = 'abc'; return v }],
    ['team mismatch', () => { const v = valid(); v.players[0][3] = 'BOS'; return v }],
  ])('rejects %s', (_, make) => expect(parseRosterIndex(make())).toBeNull())
})

describe('the committed artifact', () => {
  const index = getRosterIndex() as RosterIndex
  const history = JSON.parse(readFileSync(join(process.cwd(), 'backend/data/courtgeek/player_history.json'), 'utf8')).players
  const historyPlayers = Object.values<any>(history).map(p => ({
    id: p.identity.athlete_id, name: p.identity.display_name, shortName: p.identity.short_name,
    lastTeam: p.observations.at(-1)?.team_abbreviation ?? null,
  }))
  const merged = mergeSearchPlayers(historyPlayers, index)

  test('covers all 30 franchises, the table the backend mirrors', () => {
    const raw = JSON.parse(readFileSync(join(process.cwd(), 'backend/data/courtgeek/roster_index.json'), 'utf8'))
    expect(new Set(index.players.map(p => p.team))).toEqual(new Set(MATCHUP_OPPONENTS.map(t => t.abbreviation)))
    expect(raw.source).toBe('espn:team-roster')
    expect(raw.player_count).toBe(index.players.length)
  })
  test('every rostered player is searchable once, with a valid profile route and roster team', () => {
    expect(new Set(merged.map(p => p.id)).size).toBe(merged.length)
    for (const row of index.players) {
      const results = searchTodayIndex(row.name, merged)
      const found = results.find(r => r.href === `/players/espn/${row.id}`)
      expect(found).toMatchObject({ kind: 'player' })
      expect(found!.detail.startsWith(`Roster: ${row.team}`)).toBe(true)
      expect(row.id).toMatch(/^\d+$/)
    }
  })
  test('history players not on a roster stay findable, never as current', () => {
    const rostered = new Set(index.players.map(p => p.id))
    const former = historyPlayers.filter(p => !rostered.has(p.id))
    expect(merged.length).toBe(index.players.length + former.length)
    for (const p of former) {
      expect(searchTodayIndex(p.name, merged).find(r => r.href === `/players/espn/${p.id}`)!.detail).not.toMatch(/^Roster/)
    }
  })
})

describe('full-name search on the committed data', () => {
  const index = getRosterIndex() as RosterIndex
  const history = Object.values<any>(JSON.parse(readFileSync(join(process.cwd(), 'backend/data/courtgeek/player_history.json'), 'utf8')).players)
    .map(p => ({ id: p.identity.athlete_id, name: p.identity.display_name, shortName: p.identity.short_name, lastTeam: p.observations.at(-1)?.team_abbreviation ?? null }))
  const merged = mergeSearchPlayers(history, index)
  test.each([
    ['Stephen Curry', '3975'], ['steph', '3975'], ['S. Curry', '3975'], ['curry', '3975'],
    ['Kristaps Porziņģis', '3102531'], ['Kristaps Porzingis', '3102531'], ['porzi', '3102531'], ['kristaps', '3102531'],
    ['Nate Bittle', '4432586'], ['bittle', '4432586'],
  ])('%s finds athlete %s exactly once', (query, id) => {
    const hits = searchTodayIndex(query, merged).filter(r => r.href === `/players/espn/${id}`)
    expect(hits).toHaveLength(1)
    expect(hits[0].label).not.toMatch(/^[A-Z]\. /)
  })
  test('the roster supplies team and position over history', () => {
    expect(searchTodayIndex('Stephen Curry', merged)[0].detail).toBe('Roster: GS · G')
  })
})

describe('mergeSearchPlayers', () => {
  const roster: RosterIndex = { season: 2027, retrievedAt: '2026-11-06T05:00:00Z', players: [
    { id: '1', name: 'Traded Guy', team: 'GS', position: 'C' }, { id: '2', name: 'Roster Only', team: 'NY', position: null },
  ] }
  const history = [
    { id: '1', name: 'Traded Guy', shortName: 'T. Guy', lastTeam: 'BOS' },
    { id: '3', name: 'Former Guy', shortName: null, lastTeam: 'MIA' },
  ]
  const merged = mergeSearchPlayers(history, roster)
  const detail = (q: string, current = true) => searchTodayIndex(q, merged, current)[0].detail

  test('roster wins for team, history keeps its short name, IDs stay single', () => {
    expect(merged).toHaveLength(3)
    expect(detail('t. guy')).toBe('Roster: GS · C')
  })
  test('a last game is never presented as a current team', () => {
    expect(detail('former')).toBe('Last game: MIA')
  })
  test('roster-only player has no invented last game', () => {
    expect(detail('roster only')).toBe('Roster: NY')
    expect(detail('roster only', false)).toBe('Team unavailable')
  })
  test('another season withholds the roster team', () => {
    expect(detail('traded', false)).toBe('Last game: BOS')
  })
  test('no index leaves history search intact', () => {
    expect(mergeSearchPlayers(history, null)).toEqual(history)
  })
})
