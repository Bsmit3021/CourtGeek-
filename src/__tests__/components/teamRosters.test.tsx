import fs from 'node:fs'
import path from 'node:path'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { OpponentMatchup } from '@/components/players/OpponentMatchup'
import { TeamRosters } from '@/components/players/TeamRosters'
import { opponentByAbbreviation, type MatchupObservation, type MatchupView } from '@/lib/courtgeekMatchups'

const payload = (id: string, names: Array<[string, string]>) => ({
  timestamp: '2026-11-06T00:12:38Z', season: { displayName: '2026-27' }, team: { id },
  athletes: names.map(([athleteId, name]) => ({ id: athleteId, displayName: name, position: { abbreviation: 'G' } })),
})
const rosters: Record<string, unknown> = { 2: payload('2', [['100', 'Boston Guard']]), 18: payload('18', [['200', 'Knicks Forward']]) }
const fetchMock = jest.fn(async (url: string) => {
  const id = /teams\/(\d+)\/roster/.exec(url)![1]
  return rosters[id] ? { ok: true, json: async () => rosters[id] } : { ok: false, json: async () => ({}) }
})

beforeEach(() => {
  fetchMock.mockClear()
  global.fetch = fetchMock as unknown as typeof fetch
  AbortSignal.timeout = (() => new AbortController().signal) as typeof AbortSignal.timeout
  Element.prototype.scrollIntoView = jest.fn()
  window.history.replaceState(null, '', '/')
})

const show = (extra = {}) => render(<TeamRosters gameId="401900001" awayAbbreviation="NY" homeAbbreviation="BOS" {...extra} />)

test('fetches nothing until a team is chosen, and both teams are offered', () => {
  show()
  expect(fetchMock).not.toHaveBeenCalled()
  expect(screen.getAllByRole('button').map(b => b.textContent)).toEqual(['AwayNew York Knicks', 'HomeBoston Celtics'])
})

test('a home player opens against the away team', async () => {
  show()
  fireEvent.click(screen.getByRole('button', { name: /Boston Celtics/ }))
  const link = await screen.findByRole('link', { name: /Boston Guard/ })
  expect(link).toHaveAttribute('href', '/players/espn/100?vs=NY&from=401900001')
  expect(screen.queryByText('Knicks Forward')).toBeNull()
  expect(screen.getByRole('button', { name: /Boston Celtics/ })).toHaveAttribute('aria-pressed', 'true')
  expect(window.location.hash).toBe('#roster-BOS')
})

test('an away player opens against the home team', async () => {
  show()
  fireEvent.click(screen.getByRole('button', { name: /New York Knicks/ }))
  expect(await screen.findByRole('link', { name: /Knicks Forward/ })).toHaveAttribute('href', '/players/espn/200?vs=BOS&from=401900001')
})

test('says what the roster is, and claims no participation', async () => {
  show()
  fireEvent.click(screen.getByRole('button', { name: /Boston Celtics/ }))
  await screen.findByRole('link', { name: /Boston Guard/ })
  expect(screen.getByText(/ESPN current roster, 2026-27, retrieved/)).toHaveTextContent('does not mean a player is active, starting or expected to play')
  expect(screen.queryByText(/not who played/)).toBeNull()
})

test('a final game says the roster is not who played', async () => {
  show({ gameFinal: true })
  fireEvent.click(screen.getByRole('button', { name: /Boston Celtics/ }))
  await screen.findByRole('link', { name: /Boston Guard/ })
  expect(screen.getByText(/not who played in this game/)).toBeInTheDocument()
})

test('an unavailable roster shows no players and can retry', async () => {
  render(<TeamRosters gameId="1" awayAbbreviation="NY" homeAbbreviation="LAL" />)
  fireEvent.click(screen.getByRole('button', { name: /Lakers/ }))
  expect(await screen.findByText(/could not be loaded/)).toHaveTextContent('No players are inferred')
  expect(screen.queryByRole('link')).toBeNull()
  rosters[13] = payload('13', [['300', 'Laker']])
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('link', { name: /Laker/ })).toBeInTheDocument()
  delete rosters[13]
})

test('returning to the game reopens the team from the fragment', async () => {
  window.history.replaceState(null, '', '/#roster-NY')
  show()
  expect(await screen.findByRole('link', { name: /Knicks Forward/ })).toBeInTheDocument()
})

test('a defunct franchise gets no roster or fetch', () => {
  render(<TeamRosters gameId="1" awayAbbreviation="SEA" homeAbbreviation="BOS" />)
  expect(screen.getByRole('status')).toHaveTextContent('SEA has no verified current franchise')
  expect(screen.queryByRole('button')).toBeNull()
})

test('the controls are native buttons and links with large targets', async () => {
  show()
  const button = screen.getByRole('button', { name: /Boston Celtics/ })
  expect(button.tagName).toBe('BUTTON')
  expect(button.className).toContain('min-h-[44px]')
  fireEvent.click(button)
  const link = await screen.findByRole('link', { name: /Boston Guard/ })
  expect(link.className).toContain('min-h-[44px]')
  await waitFor(() => expect(within(link).getByText('G')).toBeInTheDocument())
})

describe('the selected game on the player page', () => {
  const opponent = opponentByAbbreviation('BOS')!
  const coverage = { seasons: [2025, 2026, 2027], currentSeason: 2027, currentSeasonInProgress: true, unavailableGames: 0, identityOmissions: 0, pendingGames: 0 }
  const o: MatchupObservation = { game_id: '401900001', date_utc: '2026-03-01T20:00:00Z', season: 2026, season_type: 2, team_espn_id: '18', minutes: 30, pts: 10, reb: 5, ast: 3, source_hash: 'h' }
  const view: MatchupView = { status: 'observed', opponent, playerName: 'P', meetings: 1, observations: [o], coverage, generatedAt: 'x' }
  const selection = { opponent, basis: 'requested', team: null, rejected: null } as const
  const game = (status: 'final' | 'not_final') => ({ id: '401900001', status, label: 'NY at BOS', teams: ['NY', 'BOS'] as [string, string] })
  const note = () => document.querySelector('[data-selected-game]')

  test('a final game warns against look-ahead and marks itself', () => {
    render(<OpponentMatchup view={view} selection={selection} action="/x" params={[]} selectedGame={game('final')} />)
    expect(note()).toHaveTextContent('They are not the three games before it')
    expect(screen.getByText('Selected game')).toBeInTheDocument()
  })
  test('a game not yet final says earlier completed meetings only', () => {
    render(<OpponentMatchup view={view} selection={selection} action="/x" params={[]} selectedGame={game('not_final')} />)
    expect(note()).toHaveTextContent('Only earlier completed meetings are shown')
  })
  test('a manual change of opponent drops the claim', () => {
    const lakers = opponentByAbbreviation('LAL')!
    render(<OpponentMatchup view={{ ...view, opponent: lakers }} selection={{ ...selection, opponent: lakers }} action="/x" params={[]} selectedGame={game('final')} />)
    expect(note()).toBeNull()
  })
  test('the form carries the game through an opponent change', () => {
    render(<OpponentMatchup view={view} selection={selection} action="/x" params={[['from', '401900001']]} />)
    expect(document.querySelector('input[name=from]')).toHaveValue('401900001')
  })
})

test('the game route stays static, with no new route or roster file reads', () => {
  const page = fs.readFileSync(path.join(process.cwd(), 'src/app/(app)/games/[id]/page.tsx'), 'utf8')
  expect(page).toContain("export const dynamic = 'force-static'")
  expect(page).toContain('export const revalidate = false')
  expect(page).not.toMatch(/searchParams|fetchTeamRoster/)
  expect(fs.readFileSync(path.join(process.cwd(), 'src/lib/matchupOpponents.ts'), 'utf8')).not.toMatch(/node:fs/)
})
