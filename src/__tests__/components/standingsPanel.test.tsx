import { fireEvent, render, screen, within } from '@testing-library/react'

import { StandingsPanel } from '@/components/standings/StandingsPanel'
import { useStandings } from '@/hooks/useStandings'
import type { TeamStanding } from '@/lib/standings'

jest.mock('@/hooks/useStandings', () => ({ useStandings: jest.fn() }))
const mock = jest.mocked(useStandings)
const read = { failed: false, retry: jest.fn() }

const team = (abbreviation: string, conference: 'East' | 'West', rank: number | null): TeamStanding => ({
  espnTeamId: abbreviation, abbreviation, name: `${abbreviation} Team`, conference, wins: 10, losses: 5,
  winPct: 0.667, conferenceRank: rank, gamesBehind: 0, streak: 1, lastTen: null, logo: null,
})
const snapshot = { status: 'ok' as const, season: 2027, seasonLabel: '2026-27', providerTimestamp: null,
  fetchedAt: '2026-11-11T15:00:00Z', teams: [team('BOS', 'East', 1), team('LAL', 'West', 1)] }

test('shows loading, then unavailable, never a partial table', () => {
  mock.mockReturnValue({ ...read, snapshot: null, freshness: 'unavailable', loading: true })
  const view = render(<StandingsPanel />)
  expect(screen.getByRole('status')).toHaveTextContent('Loading current-season standings')
  mock.mockReturnValue({ ...read, snapshot: { ...snapshot, teams: [team('BOS', 'East', 1)] }, freshness: 'current', loading: false })
  view.rerender(<StandingsPanel />)
  expect(screen.getByRole('status')).toHaveTextContent('Standings are unavailable')
  expect(screen.queryByRole('table')).toBeNull()
  expect(screen.getByRole('link', { name: 'Full standings →' })).toHaveAttribute('href', '/standings')
})

test('switches conference, links teams and discloses stale or unverified data', () => {
  mock.mockReturnValue({ ...read, snapshot, freshness: 'current', loading: false })
  const view = render(<StandingsPanel />)
  const table = () => screen.getByRole('table')
  expect(within(table()).getByRole('link', { name: 'BOS Team' })).toHaveAttribute('href', '/teams/BOS')
  expect(within(table()).queryByRole('link', { name: 'LAL Team' })).toBeNull()
  expect(screen.getByRole('status')).not.toHaveTextContent('Stale')
  fireEvent.click(screen.getByRole('button', { name: 'West' }))
  expect(within(table()).getByRole('link', { name: 'LAL Team' })).toBeInTheDocument()
  mock.mockReturnValue({ ...read, snapshot: { ...snapshot, teams: [team('BOS', 'East', null), team('LAL', 'West', null)] }, freshness: 'stale', loading: false })
  view.rerender(<StandingsPanel />)
  expect(screen.getByRole('status')).toHaveTextContent('Seeds unverified')
  expect(screen.getByRole('status')).toHaveTextContent('Stale')
})
