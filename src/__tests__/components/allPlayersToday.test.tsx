import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AllPlayersToday } from '@/components/today/AllPlayersToday'
import type { AllPlayersToday as Data, SlatePlayer } from '@/lib/allPlayersToday'

const hr = (over: number, under: number) => ({ over, under, push: 0, sample: over + under, missing: 0, rate: over / (over + under) })
const player = (id: string, name: string, team: string, opponent: string, gameId: string, line: number | null): SlatePlayer => ({
  athleteId: id, name, team, position: 'G', opponent, home: team === 'BOS' || team === 'LAL', gameId, commence: '2026-11-11T00:00:00Z',
  dates: ['2026-11-01T00:00:00Z', '2026-11-03T00:00:00Z'], gamesObserved: 2,
  markets: {
    pts: { line, books: line === null ? 0 : 3, l5: line === null ? null : hr(3, 2), l10: line === null ? null : hr(6, 4), values: [22, 18] },
    reb: { line: null, books: 0, l5: null, l10: null, values: [4, 6] },
    ast: { line: 5.5, books: 1, l5: hr(1, 1), l10: hr(1, 1), values: [7, 3] },
  },
})
const data: Data = {
  games: [{ gameId: 'g1', commence: '2026-11-11T00:00:00Z', home: 'BOS', away: 'NYK' }, { gameId: 'g2', commence: '2026-11-11T02:00:00Z', home: 'LAL', away: 'DEN' }],
  players: [player('1', 'Jay Guard', 'BOS', 'NYK', 'g1', 24.5), player('2', 'Mo Wing', 'NYK', 'BOS', 'g1', null), player('3', 'Lee Big', 'LAL', 'DEN', 'g2', 11.5)],
  oddsGeneratedAt: new Date().toISOString(), historyGeneratedAt: '2026-11-10T09:00:00Z', rosterRetrievedAt: '2026-11-10T09:00:00Z',
}
const names = { BOS: 'Boston Celtics', NYK: 'New York Knicks', LAL: 'Los Angeles Lakers', DEN: 'Denver Nuggets' }

beforeEach(() => {
  global.fetch = jest.fn().mockResolvedValue({ ok: true, json: async () => ({ injuries: [
    { id: '2', displayName: 'Boston Celtics', injuries: [{ athlete: { displayName: 'Jay Guard', position: { abbreviation: 'G' } }, status: 'Questionable', shortComment: 'Ankle' }] },
    { id: '18', displayName: 'New York Knicks', injuries: [] },
  ] }) }) as any
})

test('cards show sourced lines and past-game counts; a missing line says so, with no numbers', async () => {
  const view = render(<AllPlayersToday data={data} teamNames={names} />)
  const jay = view.container.querySelector('[data-slate-player="1"]')!
  expect(jay).toHaveTextContent('BOS vs NYK')
  expect(jay).toHaveTextContent('PTS 24.5 · 3 books')
  expect(jay).toHaveTextContent('L5 O 3/5 U 2/5 · L10 O 6/10 U 4/10')
  expect(jay).toHaveAttribute('href', '/players/espn/1?from=g1#prop-observation')
  expect(jay.querySelector('[data-headshot="initials"]')).toHaveTextContent('JG')
  const mo = view.container.querySelector('[data-slate-player="2"]')!
  expect(mo).toHaveTextContent('No PTS line published')
  expect(mo.querySelector('[data-hit]')).toBeNull()
  // Counts, never a percentage or probability on a card.
  view.container.querySelectorAll('[data-slate-player]').forEach(card => expect(card.textContent).not.toMatch(/probab|%/))
  await waitFor(() => expect(jay.querySelector('[data-availability="listed"]')).toHaveTextContent('Questionable'))
  expect(mo.querySelector('[data-availability="not-listed"]')).toHaveTextContent('Not listed')
  expect(global.fetch).toHaveBeenCalledTimes(1)
})

test('search, game, team, stat and with-line filters narrow the list', () => {
  const view = render(<AllPlayersToday data={data} teamNames={names} />)
  const count = () => view.container.querySelectorAll('[data-slate-player]').length
  expect(count()).toBe(3)
  fireEvent.change(screen.getByPlaceholderText('Search players'), { target: { value: 'lee' } })
  expect(count()).toBe(1)
  fireEvent.change(screen.getByPlaceholderText('Search players'), { target: { value: '' } })
  fireEvent.change(screen.getByRole('combobox', { name: 'Game' }), { target: { value: 'g1' } })
  expect(count()).toBe(2)
  expect(within(screen.getByRole('combobox', { name: 'Team' })).queryByRole('option', { name: 'LAL' })).toBeNull()
  fireEvent.change(screen.getByRole('combobox', { name: 'Team' }), { target: { value: 'NYK' } })
  expect(count()).toBe(1)
  fireEvent.change(screen.getByRole('combobox', { name: 'Team' }), { target: { value: '' } })
  fireEvent.click(screen.getByRole('checkbox'))
  expect(count()).toBe(1)
  fireEvent.click(screen.getByRole('button', { name: 'REB' }))
  expect(screen.getByText('No players match these filters.')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'AST' }))
  expect(count()).toBe(2)
  expect(view.container.querySelector('[data-slate-player="1"]')).toHaveTextContent('AST 5.5 · 1 book')
})

test('an unreachable injury report says so instead of implying availability', async () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<AllPlayersToday data={data} teamNames={names} />)
  await waitFor(() => expect(view.container.querySelector('[data-slate-player="1"]')).toHaveTextContent('Status unavailable'))
})

test('no lines and no players are honest empty states', () => {
  const none = render(<AllPlayersToday data={{ ...data, oddsGeneratedAt: null }} teamNames={names} />)
  expect(none.container).toHaveTextContent('No lines published for this slate')
  none.unmount()
  jest.mocked(global.fetch).mockClear()
  render(<AllPlayersToday data={{ ...data, players: [] }} teamNames={names} />)
  expect(screen.getByRole('status')).toHaveTextContent('No players are available for this slate')
  expect(global.fetch).not.toHaveBeenCalled()
})

test('the stats stamp says what it dates: when player stats were last updated, not the slate day', () => {
  render(<AllPlayersToday data={data} teamNames={names} />)
  const stamp = document.querySelector('[data-all-players-stamp]')
  expect(stamp).toHaveTextContent('Player stats updated Nov 10, 4:00 AM ET')
  expect(stamp?.textContent).not.toMatch(/· Stats /)
})
