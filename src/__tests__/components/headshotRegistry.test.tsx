import { fireEvent, render, screen } from '@testing-library/react'

// A labelled test registry (not real approvals): 1966 approved for roster
// pages only, as in the planned pilot; 4065648 also for the profile; 3975
// missing its credit.
jest.mock('@/data/athleteImages.json', () => [
  { provider: 'espn', subject: { provider: 'espn', id: '4065648' }, src: '/athletes/espn/4065648.jpg', displayContexts: ['player-profile'],
    provenance: { sourceUrl: 'https://commons.wikimedia.org/wiki/File:Test2.jpg', verifiedAt: '2026-11-08T00:00:00Z' },
    permission: { status: 'permitted', basis: 'CC BY 2.0 (Wikimedia Commons); likeness reviewed by Reviewer', reference: 'https://commons.wikimedia.org/wiki/File:Test2.jpg', verifiedAt: '2026-11-08T00:00:00Z' },
    attribution: { author: 'Erik Drost', license: 'CC BY 2.0', licenseUrl: 'https://creativecommons.org/licenses/by/2.0', sourceUrl: 'https://commons.wikimedia.org/wiki/File:Test2.jpg' } },
  { provider: 'espn', subject: { provider: 'espn', id: '1966' }, src: '/athletes/espn/1966.jpg', displayContexts: ['team-roster', 'game-roster'],
    provenance: { sourceUrl: 'https://commons.wikimedia.org/wiki/File:Test.jpg', verifiedAt: '2026-11-08T00:00:00Z' },
    permission: { status: 'permitted', basis: 'CC BY 2.0 (Wikimedia Commons); likeness reviewed by Reviewer', reference: 'https://commons.wikimedia.org/wiki/File:Test.jpg', verifiedAt: '2026-11-08T00:00:00Z' },
    attribution: { author: 'Erik Drost', license: 'CC BY 2.0', licenseUrl: 'https://creativecommons.org/licenses/by/2.0', sourceUrl: 'https://commons.wikimedia.org/wiki/File:Test.jpg' } },
  { provider: 'espn', subject: { provider: 'espn', id: '3975' }, src: '/athletes/espn/3975.jpg',
    provenance: { sourceUrl: 'https://commons.wikimedia.org/wiki/File:NoCredit.jpg', verifiedAt: '2026-11-08T00:00:00Z' },
    permission: { status: 'permitted', basis: 'x', reference: 'y', verifiedAt: '2026-11-08T00:00:00Z' }, displayContexts: ['team-roster'] },
])
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }), useSearchParams: () => new URLSearchParams() }))

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import { TeamRoster } from '@/components/teams/TeamRoster'
import { VERIFIED_ATHLETE_IMAGES, permittedAthleteImage } from '@/lib/athleteIdentity'
import type { PlayerProfile } from '@/lib/playerProfile'

test('registry photos without a licence credit are dropped before any check', () => {
  expect(VERIFIED_ATHLETE_IMAGES.map((a) => a.subject.id)).toEqual(['4065648', '1966'])
  expect(permittedAthleteImage({ provider: 'espn', id: '3975' }, 'team-roster')).toBeNull()
  // Same number, different provider: a different person.
  expect(permittedAthleteImage({ provider: 'nba', id: '1966' }, 'team-roster')).toBeNull()
})

test('a registered photo takes priority in its context and other players use ESPN', () => {
  const view = render(<TeamRoster team="PHI" games={[]} snapshot={{ season: 2027, retrievedAt: new Date().toISOString() }}
    players={[{ id: '1966', name: 'LeBron James', team: 'PHI', position: 'F' }, { id: '3975', name: 'Stephen Curry', team: 'PHI', position: 'G' }]} />)
  const lebron = view.container.querySelector('[data-roster-player="1966"] img')!
  expect(lebron).toHaveAttribute('src', '/athletes/espn/1966.jpg')
  expect(lebron).toHaveAttribute('loading', 'lazy')
  expect(view.container.querySelector('[data-roster-player="3975"] img')).toHaveAttribute('src', 'https://a.espncdn.com/i/headshots/nba/players/full/3975.png')
  fireEvent.error(lebron)
  expect(view.container.querySelector('[data-roster-player="1966"] [data-headshot="initials"]')).toHaveTextContent('LJ')
  view.unmount()
  const list = render(<PlayerHeadshot identity={{ provider: 'espn', id: '1966' }} name="LeBron James" context="game-roster" />)
  expect(list.container.querySelector('img')).toHaveAttribute('src', '/athletes/espn/1966.jpg')
  list.unmount()
  // The registered local photo stays scoped; other contexts use the provider headshot.
  for (const context of ['player-profile', 'mvp-watchlist'] as const) {
    const other = render(<PlayerHeadshot identity={{ provider: 'espn', id: '1966' }} name="LeBron James" context={context} />)
    expect(other.container.querySelector('img')).toHaveAttribute('src', 'https://a.espncdn.com/i/headshots/nba/players/full/1966.png')
    other.unmount()
  }
})

test('a roster-only photo stays off the profile, which shows initials and no credit', () => {
  const profile = { status: 'unavailable', reason: 'context_required', identity: { provider: 'espn', id: '1966' }, game: null } as unknown as PlayerProfile
  const view = render(<PlayerProfileView profile={profile} />)
  expect(view.container.querySelector('img')).toBeNull()
  expect(view.container.querySelector('[data-headshot="initials"]')).toBeInTheDocument()
  expect(document.querySelector('[data-photo-credit]')).toBeNull()
})

test('a profile-approved photo shows with an accessible author, licence and source credit', () => {
  const profile = { status: 'unavailable', reason: 'context_required', identity: { provider: 'espn', id: '4065648' }, game: null } as unknown as PlayerProfile
  render(<PlayerProfileView profile={profile} />)
  const credit = document.querySelector('[data-photo-credit]')!
  expect(credit).toHaveTextContent('Photo: Erik Drost, CC BY 2.0, via Wikimedia Commons. Resized.')
  expect(screen.getByRole('link', { name: 'CC BY 2.0' })).toHaveAttribute('href', 'https://creativecommons.org/licenses/by/2.0')
  expect(screen.getByRole('link', { name: 'Wikimedia Commons' })).toHaveAttribute('href', 'https://commons.wikimedia.org/wiki/File:Test2.jpg')
  expect(screen.queryByText('Portrait unavailable')).not.toBeInTheDocument()
})

test('a profile without an approved photo shows initials and no credit', () => {
  const profile = { status: 'unavailable', reason: 'context_required', identity: { provider: 'espn', id: '3975' }, game: null } as unknown as PlayerProfile
  const view = render(<PlayerProfileView profile={profile} />)
  expect(view.container.querySelector('[data-headshot="initials"]')).toBeInTheDocument()
  expect(document.querySelector('[data-photo-credit]')).toBeNull()
})

test('roster lists credit each shown photo beside the list, and only those', () => {
  const view = render(<TeamRoster team="PHI" games={[]} snapshot={{ season: 2027, retrievedAt: new Date().toISOString() }}
    players={[{ id: '1966', name: 'LeBron James', team: 'PHI', position: 'F' }, { id: '3975', name: 'Stephen Curry', team: 'PHI', position: 'G' }]} />)
  const credits = view.container.querySelector('[data-photo-credits]')!
  expect(credits).toHaveTextContent('LeBron James by Erik Drost, CC BY 2.0 (source)')
  expect(credits.querySelector('a[rel="license noopener"]')).toHaveAttribute('href', 'https://creativecommons.org/licenses/by/2.0')
  expect(credits.querySelector('[data-photo-credit-for="3975"]')).toBeNull()
})
