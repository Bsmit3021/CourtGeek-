import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AllPlayersToday } from '@/components/today/AllPlayersToday'
import { DIRECTORY_WINDOW, directoryForms } from '@/lib/playerDirectory'
import { PLAYER_HISTORY_MAX_WINDOW, type PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { AllPlayersToday as Data, SlatePlayer } from '@/lib/allPlayersToday'

const hr = (over: number, under: number) => ({ over, under, push: 0, sample: over + under, missing: 0, rate: over / (over + under) })
const player = (id: string, name: string, team: string, opponent: string, gameId: string, line: number | null): SlatePlayer => ({
  athleteId: id, name, team, position: 'G', opponent, home: team === 'BOS' || team === 'LAL', gameId, commence: '2026-11-11T00:00:00Z',
  dates: ['2026-11-01T00:00:00Z', '2026-11-03T00:00:00Z'], gamesObserved: 2, prominence: { tier: 2, minutes: 20, production: 25, games: 2 },
  markets: {
    pts: { line, books: line === null ? 0 : 3, price: line === null ? null : { over: -110, under: -115, bookmaker: 'DraftKings', lastUpdate: '2026-11-11T14:35:00Z' }, l5: line === null ? null : hr(3, 2), l10: line === null ? null : hr(6, 4), values: [22, 18] },
    reb: { line: null, books: 0, price: null, l5: null, l10: null, values: [4, 6] },
    ast: { line: 5.5, books: 1, price: null, l5: hr(1, 1), l10: hr(1, 1), values: [7, 3] },
  },
})
const data: Data = {
  games: [{ gameId: 'g1', commence: '2026-11-11T00:00:00Z', home: 'BOS', away: 'NYK', lines: 'published' }, { gameId: 'g2', commence: '2026-11-11T02:00:00Z', home: 'LAL', away: 'DEN', lines: 'published' }],
  players: [player('1', 'Jay Guard', 'BOS', 'NYK', 'g1', 24.5), player('2', 'Mo Wing', 'NYK', 'BOS', 'g1', null), player('3', 'Lee Big', 'LAL', 'DEN', 'g2', 11.5)],
  oddsGeneratedAt: new Date().toISOString(), historyGeneratedAt: '2026-11-10T09:00:00Z', rosterRetrievedAt: '2026-11-10T09:00:00Z',
}
const rows = (pts: Array<number | null>) => pts.map((value, i) => ({ minutes: 20 + i, pts: value, reb: 4 + i, ast: 3 + i }))
const history = { window_max: 20, players: {
  'espn:1': { completed_observations: 25, observations: rows(Array.from({ length: 20 }, (_, i) => (i < 15 ? 30 : 10))) },
  'espn:2': { completed_observations: 3, observations: rows([40, null, 20]) },
} } as unknown as PlayerHistoryArtifact
const forms = directoryForms(data.players, history)
const names = { BOS: 'Boston Celtics', NYK: 'New York Knicks', LAL: 'Los Angeles Lakers', DEN: 'Denver Nuggets' }

beforeEach(() => {
  global.fetch = jest.fn().mockResolvedValue({ ok: true, json: async () => ({ injuries: [
    { id: '2', displayName: 'Boston Celtics', injuries: [{ athlete: { displayName: 'Jay Guard', position: { abbreviation: 'G' } }, status: 'Questionable', shortComment: 'Ankle' }] },
    { id: '18', displayName: 'New York Knicks', injuries: [] },
  ] }) }) as any
})

const show = (over: Partial<Data> = {}) =>
  render(<AllPlayersToday data={{ ...data, ...over }} teamNames={names} forms={forms} />)
const row = (id: string) => document.querySelector(`[data-slate-player="${id}"]`)!
const cell = (id: string, key: string) => row(id).querySelector(`[data-cell="${key}"]`)!.textContent
const order = () => Array.from(document.querySelectorAll('[data-slate-player]')).map(r => r.getAttribute('data-slate-player'))
const choose = (name: string, value: string) => fireEvent.change(screen.getByRole('combobox', { name }), { target: { value } })

test('rows show per-game averages over up to twenty appearances and say so', () => {
  show()
  expect(document.querySelector('[data-averaging-period]')).toHaveTextContent('last 20 completed games, or all where there are fewer')
  // 15 games of 30 and 5 of 10, over the twenty published.
  expect([cell('1', 'games'), cell('1', 'pts'), cell('1', 'min')]).toEqual(['20', '25.0', '29.5'])
  // A missing value is left out of its average, not counted as zero.
  expect([cell('2', 'games'), cell('2', 'pts'), cell('2', 'reb')]).toEqual(['3', '30.0', '5.0'])
  // No history at all stays absent.
  expect([cell('3', 'games'), cell('3', 'pts'), cell('3', 'min')]).toEqual(['0', '—', '—'])
  expect(row('1').querySelector('a')).toHaveAttribute('href', '/players/espn/1?from=g1#prop-observation')
  const photo = row('1').querySelector('[data-headshot="image"] img')!
  expect(photo).toHaveAttribute('src', 'https://a.espncdn.com/i/headshots/nba/players/full/1.png')
  // A photo that fails to load leaves the initials in its place.
  fireEvent.error(photo)
  expect(row('1').querySelector('[data-headshot="initials"]')).toHaveTextContent('JG')
  expect(row('1')).toHaveTextContent('BOS · G · vs NYK')
  expect(document.body.textContent).not.toMatch(/\bL(3|5|10)\b|season average/i)
})

test('posted lines keep their price, book count and past-game count; a missing line has no numbers', async () => {
  show()
  const jay = row('1').querySelector('[data-line]')!
  expect(jay).toHaveAttribute('data-line', '24.5')
  expect(jay).toHaveTextContent('24.53 books')
  expect(jay.querySelector('[data-hit]')).toHaveTextContent('over in 15 of 20')
  expect(jay.querySelector('[data-price-source]')).toHaveTextContent('O -110 · U -115 · DraftKings 9:35 AM ET')
  expect(row('2').querySelector('[data-line]')).toHaveTextContent('No PTS line')
  expect(row('2').querySelector('[data-hit]')).toBeNull()
  // Counts, never a percentage or probability in a row.
  document.querySelectorAll('[data-slate-player]').forEach(r => expect(r.textContent).not.toMatch(/probab|%/))
  await waitFor(() => expect(row('1').querySelector('[data-availability="listed"]')).toHaveTextContent('Questionable'))
  expect(row('2').querySelector('[data-availability="not-listed"]')).toHaveTextContent('No injury listed')
  expect(global.fetch).toHaveBeenCalledTimes(1)
})

test('search, game, team, position, line statistic and with-line filters narrow the table', () => {
  show({ players: data.players.map(p => (p.athleteId === '3' ? { ...p, position: 'C' } : p)) })
  expect(order()).toHaveLength(3)
  fireEvent.change(screen.getByPlaceholderText('Search players'), { target: { value: 'lee' } })
  expect(order()).toEqual(['3'])
  fireEvent.change(screen.getByPlaceholderText('Search players'), { target: { value: '' } })
  choose('Position', 'C')
  expect(order()).toEqual(['3'])
  choose('Position', '')
  choose('Game', 'g1')
  expect(order()).toHaveLength(2)
  expect(within(screen.getByRole('combobox', { name: 'Team' })).queryByRole('option', { name: 'Los Angeles Lakers' })).toBeNull()
  choose('Team', 'NYK')
  expect(order()).toEqual(['2'])
  choose('Team', '')
  fireEvent.click(screen.getByRole('checkbox'))
  expect(order()).toEqual(['1'])
  fireEvent.click(screen.getByRole('button', { name: 'REB' }))
  expect(screen.getByText('No players match these filters.')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'AST' }))
  expect(order()).toHaveLength(2)
  fireEvent.click(screen.getByRole('button', { name: 'REB' }))
  fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
  expect(order()).toHaveLength(3)
})

test('sorting works from the menu and the headers, with absent values last either way', () => {
  show()
  expect(order()).toEqual(['1', '2', '3'])
  choose('Sort by', 'pts')
  expect(order()).toEqual(['2', '1', '3'])
  const header = () => screen.getByRole('button', { name: /sort by points/ }).closest('th')!
  expect(header()).toHaveAttribute('aria-sort', 'descending')
  fireEvent.click(screen.getByRole('button', { name: /sort by points/ }))
  expect(header()).toHaveAttribute('aria-sort', 'ascending')
  expect(order()).toEqual(['1', '2', '3'])
  fireEvent.click(screen.getByRole('button', { name: /sort by games played/ }))
  expect(order()).toEqual(['1', '2', '3'])
  choose('Sort by', 'name')
  expect(order()).toEqual(['1', '3', '2'])
  fireEvent.click(screen.getByRole('button', { name: 'Player: sort by name' }))
  expect(order()).toEqual(['2', '3', '1'])
  choose('Sort by', 'role')
  expect(order()).toEqual(['1', '2', '3'])
})

test('the directory averages the same window the contract publishes', () => {
  expect(DIRECTORY_WINDOW).toBe(PLAYER_HISTORY_MAX_WINDOW)
})

test('a ten-game publication is labelled as ten', () => {
  render(<AllPlayersToday data={data} teamNames={names} forms={forms} windowMax={10} />)
  expect(document.querySelector('[data-averaging-period]')).toHaveTextContent('last 10 completed games')
})

test('an unreachable injury report says so instead of implying availability', async () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  show()
  await waitFor(() => expect(row('1')).toHaveTextContent('Status unavailable'))
})

test('no lines and no players are honest empty states', () => {
  const none = show({ oddsGeneratedAt: null })
  expect(none.container).toHaveTextContent('No lines published for this slate')
  none.unmount()
  jest.mocked(global.fetch).mockClear()
  show({ players: [] })
  expect(screen.getByRole('status')).toHaveTextContent('No players are available for this slate')
  expect(global.fetch).not.toHaveBeenCalled()
})

test('the stats stamp says what it dates: when player stats were last updated, not the slate day', () => {
  show()
  const stamp = document.querySelector('[data-all-players-stamp]')
  expect(stamp).toHaveTextContent('Player stats updated Nov 10, 4:00 AM ET')
  expect(stamp?.textContent).not.toMatch(/· Stats /)
})

test('a game without lines says why, and odds, injury and availability stay separate', async () => {
  const bare = (id: string, team: string, gameId: string) => {
    const p = player(id, `Bench ${id}`, team, 'X', gameId, null)
    return { ...p, markets: { ...p.markets, ast: { ...p.markets.ast, line: null, books: 0, l5: null, l10: null } } }
  }
  show({ games: [{ ...data.games[0], lines: 'tipped_before_fetch' }, { ...data.games[1], lines: 'not_posted' }],
    players: [bare('7', 'BOS', 'g1'), bare('8', 'LAL', 'g2')] })
  const early = row('7')
  expect(early.querySelector('[data-no-lines]')).toHaveTextContent('Lines were not captured before tip-off')
  expect(row('8').querySelector('[data-no-lines]')).toHaveTextContent('Lines not posted yet')
  // Still listed, with no prices and a status that never claims the player will play.
  expect(early.textContent).not.toMatch(/O -1|U -1/)
  await waitFor(() => expect(early.querySelector('[data-availability]')).toBeTruthy())
  expect(early.textContent).not.toMatch(/will play|confirmed/i)
})
