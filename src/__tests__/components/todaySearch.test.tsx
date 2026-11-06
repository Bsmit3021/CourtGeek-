import { fireEvent, render, screen } from '@testing-library/react'
import { TodaySearch } from '@/components/today/TodaySearch'

const push = jest.fn()
jest.mock('next/navigation', () => ({ useRouter: () => ({ push }) }))
const players = [{ id: '3975', name: 'Stephen Curry', shortName: 'S. Curry', lastTeam: 'GS' }]
const setup = (value: string) => {
  render(<TodaySearch players={players} />)
  const input = screen.getByRole('combobox')
  fireEvent.focus(input)
  fireEvent.change(input, { target: { value } })
  return input
}
beforeEach(() => push.mockClear())

test('labels each result as a team or player', () => {
  setup('s')
  expect(screen.getAllByRole('option').some(o => /^Team/.test(o.textContent!))).toBe(true)
})
test('clicking a player opens the profile', () => {
  setup('curry')
  const option = screen.getByRole('option')
  expect(option).toHaveTextContent('Player')
  expect(option).toHaveTextContent('Last game: GS')
  fireEvent.click(option)
  expect(push).toHaveBeenCalledWith('/players/espn/3975')
})
test('arrows set the active option, focus stays in the field, Enter opens a team', () => {
  const input = setup('knicks')
  input.focus()
  fireEvent.keyDown(input, { key: 'ArrowDown' })
  expect(input).toHaveAttribute('aria-activedescendant', screen.getByRole('option').id)
  expect(screen.getByRole('option')).toHaveAttribute('aria-selected', 'true')
  expect(document.activeElement).toBe(input)
  fireEvent.keyDown(input, { key: 'Enter' })
  expect(push).toHaveBeenCalledWith('/teams/NY')
})
test('Enter with nothing active takes the first result', () => {
  fireEvent.keyDown(setup('curry'), { key: 'Enter' })
  expect(push).toHaveBeenCalledWith('/players/espn/3975')
})
test('Escape closes, then clears', () => {
  const input = setup('curry')
  fireEvent.keyDown(input, { key: 'Escape' })
  expect(input).toHaveAttribute('aria-expanded', 'false')
  expect(input).toHaveValue('curry')
  fireEvent.keyDown(input, { key: 'Escape' })
  expect(input).toHaveValue('')
})
test('no results explains itself and Enter does nothing', () => {
  const input = setup('zzzz')
  expect(screen.getByRole('status')).toHaveTextContent('No teams or players match “zzzz”')
  fireEvent.keyDown(input, { key: 'Enter' })
  expect(push).not.toHaveBeenCalled()
})

describe('roster index disclosure', () => {
  const NOW = Date.parse('2026-11-06T12:00:00Z')
  const rostered = [{ id: '9', name: 'Drew Timme', shortName: null, lastTeam: null, currentTeam: 'PHX', position: 'F' }]
  const note = (view: ReturnType<typeof render>) => view.container.querySelector('[data-roster-note]')
  beforeEach(() => { jest.useFakeTimers().setSystemTime(NOW) })
  afterEach(() => jest.useRealTimers())

  test('a recent snapshot shows the roster team and no note', () => {
    const view = render(<TodaySearch players={rostered} roster={{ season: 2027, retrievedAt: '2026-11-05T11:00:00Z' }} />)
    expect(note(view)).toBeNull()
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: 'timme' } })
    expect(screen.getByRole('option')).toHaveTextContent('Roster: PHX · F')
  })
  test('an old snapshot is disclosed but keeps its team', () => {
    const view = render(<TodaySearch players={rostered} roster={{ season: 2027, retrievedAt: '2026-10-20T11:00:00Z' }} />)
    expect(note(view)).toHaveTextContent(/last changed Oct 20, 2026\. Player teams may be out of date/)
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: 'timme' } })
    expect(screen.getByRole('option')).toHaveTextContent('Roster: PHX')
  })
  test('another season withholds the team and says why', () => {
    const view = render(<TodaySearch players={rostered} roster={{ season: 2026, retrievedAt: '2026-06-01T11:00:00Z' }} />)
    expect(note(view)).toHaveTextContent('from another season')
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: 'timme' } })
    expect(screen.getByRole('option')).toHaveTextContent('Team unavailable')
  })
})
