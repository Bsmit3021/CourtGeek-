import { fireEvent, render, screen } from '@testing-library/react'

import { ConferenceStandings } from '@/components/standings/ConferenceStandings'
import { StandingsPanel } from '@/components/standings/StandingsPanel'
import { TeamRecord } from '@/components/teams/TeamRecord'
import { TodayTeams } from '@/components/today/TodayTeams'
import { useStandings } from '@/hooks/useStandings'

jest.mock('@/hooks/useStandings', () => ({ useStandings: jest.fn() }))
const mock = jest.mocked(useStandings)
const retry = jest.fn()
const none = { snapshot: null, freshness: 'unavailable' as const, retry }

const surfaces = [
  ['standings page', () => <ConferenceStandings />],
  ['standings panel', () => <StandingsPanel />],
  ['team record', () => <TeamRecord abbreviation="BOS" />],
  ['team list', () => <TodayTeams teams={[]} />],
] as const

beforeEach(() => { retry.mockReset() })

describe.each(surfaces)('%s', (_name, surface) => {
  test('a failed read says so and offers a retry that keeps its place while running', () => {
    mock.mockReturnValue({ ...none, loading: false, failed: true })
    const view = render(surface())
    expect(view.container).toHaveTextContent(/unavailable/i)
    expect(view.container).not.toHaveTextContent(/Loading/)
    const button = screen.getByRole('button', { name: 'Try again' })
    button.focus()
    fireEvent.click(button)
    expect(retry).toHaveBeenCalledTimes(1)

    mock.mockReturnValue({ ...none, loading: true, failed: true })
    view.rerender(surface())
    const waiting = screen.getByRole('button', { name: 'Trying again…' })
    expect(waiting).toBe(button)
    expect(waiting).toHaveFocus()
    expect(waiting).toHaveAttribute('aria-disabled', 'true')
    fireEvent.click(waiting)
    expect(retry).toHaveBeenCalledTimes(1)
  })

  test('a first read in progress offers no retry', () => {
    mock.mockReturnValue({ ...none, loading: true, failed: false })
    const view = render(surface())
    expect(view.container).toHaveTextContent(/Loading/)
    expect(screen.queryByRole('button', { name: /again/i })).toBeNull()
  })
})
