/** The profile's history states and the record's freshness note. */
import { render, screen } from '@testing-library/react'
import { HistoryFreshness } from '@/components/players/HistoryFreshness'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import { playerHistoryView, type PlayerHistoryArtifact, type PlayerHistoryFreshness } from '@/lib/courtgeekPlayerHistory'
import type { PlayerProfile } from '@/lib/playerProfile'

jest.mock('next/navigation', () => ({ useRouter: () => ({ back: jest.fn() }), useSearchParams: () => new URLSearchParams() }))

const identity = { provider: 'espn', id: '900000001' } as const
const profile = { identity, status: 'unavailable', reason: 'context_required', game: null } as PlayerProfile
const artifact = { generated_at: '2026-10-28T07:40:00+00:00', schema_version: 6, basis: 'observed', window_max: 20,
  athletes: 0, observations: 0, players: {} } as PlayerHistoryArtifact

test.each([
  ['an unobserved athlete', playerHistoryView(artifact, identity, 20), 'athlete_unobserved', 'No completed appearance is recorded'],
  ['an unpublished record', playerHistoryView(null, identity, 20), 'artifact_unavailable', 'a gap in publication, not a statement about this player'],
] as const)('%s gets its own message and no chart', (_, history, status, message) => {
  render(<PlayerProfileView profile={profile} history={history} />)
  expect(screen.getByRole('heading', { name: 'Game history' })).toBeInTheDocument()
  expect(document.querySelector('[data-history-status]')).toHaveAttribute('data-history-status', status)
  expect(document.querySelector('[data-history-status]')).toHaveTextContent(message)
  expect(screen.queryByRole('table')).toBeNull()
})

test('a profile given no history renders no history section at all', () => {
  render(<PlayerProfileView profile={profile} />)
  expect(screen.queryByRole('heading', { name: 'Game history' })).toBeNull()
  expect(screen.queryByRole('table')).toBeNull()
})

describe('freshness note', () => {
  const base = { published_at: '2026-10-28T07:40:00+00:00', latest_game_at: '2026-10-12T23:00:00+00:00', checked_at: '2026-11-05T11:05:00+00:00' }
  const show = (freshness: PlayerHistoryFreshness) => render(<HistoryFreshness freshness={freshness} />).container.querySelector('[data-freshness]')!

  test('checked says what was checked, not that the record is complete', () => {
    const note = show({ ...base, status: 'checked' })
    expect(note).toHaveTextContent('Recently checked')
    expect(note).toHaveTextContent("No completed game this site tracks is newer than this record's latest game (Oct 12, 2026).")
    expect(note).toHaveTextContent('That does not confirm every game is included.')
    expect(note.querySelector('details')!.open).toBe(false)
    expect(note.querySelector('p')).not.toHaveTextContent('That does not confirm')
    expect(note).not.toHaveTextContent(/up to date|Every game this site has recorded as final is included/i)
    expect(note).toHaveTextContent('Published Oct 28, 2026, 3:40 AM ET.')
    expect(note).toHaveTextContent('Results last checked Nov 5, 2026, 6:05 AM ET.')
    expect(note.querySelector('time')).toHaveAttribute('datetime', base.published_at)
  })
  test('delayed names how many finals the record is missing', () => {
    const note = show({ ...base, status: 'delayed', missing_games: 3, latest_missing_at: '2026-10-14T02:30:00+00:00' })
    expect(note).toHaveTextContent('Behind')
    expect(note.querySelector('details')).toBeNull()
    expect(note).toHaveTextContent('3 completed games after Oct 12, 2026 are final on this site but not yet in this record (latest Oct 13, 2026).')
  })
  test('stale says the daily check has stopped and when it last succeeded', () => {
    const note = show({ ...base, status: 'stale', checked_at: '2026-11-01T11:05:00+00:00' })
    expect(note).toHaveTextContent('Not recently confirmed')
    expect(note).toHaveTextContent('Results last checked Nov 1, 2026, 6:05 AM ET.')
  })
  test('unconfirmed claims no status and shows only what is known', () => {
    const note = show({ ...base, status: 'unconfirmed', checked_at: null })
    expect(note).toHaveTextContent('could not be confirmed')
    expect(note.querySelector('strong')).toBeNull()
    expect(note).not.toHaveTextContent(/Recently checked|Behind|Not recently|last checked/)
  })
})
