import { fireEvent, render, screen } from '@testing-library/react'
import { PhotoCredits } from '@/components/players/PhotoCredits'
import { PlayerHeadshot, initialsOf } from '@/components/players/PlayerHeadshot'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import { TeamRoster } from '@/components/teams/TeamRoster'
import type { AthleteImageAsset } from '@/lib/athleteIdentity'
import { opponentByAbbreviation } from '@/lib/matchupOpponents'
import type { PlayerProfile } from '@/lib/playerProfile'

jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }), useSearchParams: () => new URLSearchParams() }))

const identity = { provider: 'espn', id: '2490149' } as const
const permitted: AthleteImageAsset = {
  provider: 'espn', subject: identity, src: '/athletes/espn/2490149.png',
  provenance: { sourceUrl: 'https://example.org/licence/2490149', verifiedAt: '2026-11-01T00:00:00Z' },
  permission: { status: 'permitted', basis: 'Licensed headshot', reference: 'LIC-1', verifiedAt: '2026-11-01T00:00:00Z' },
  displayContexts: ['team-roster', 'game-roster', 'player-profile'],
}

describe('PlayerHeadshot', () => {
  test('defaults to styled initials and requests no image', () => {
    const view = render(<PlayerHeadshot identity={identity} name="CJ McCollum" context="team-roster" />)
    expect(view.container.querySelector('img')).toBeNull()
    expect(view.container.querySelector('[data-headshot="initials"]')).toHaveTextContent('CM')
    expect(view.container.firstElementChild).toHaveAttribute('aria-hidden', 'true')
    expect(initialsOf(null)).toBe('—')
    expect(initialsOf("  de'Aaron  fox ")).toBe('DF')
  })
  test('never builds a CDN URL or accepts an asset for another athlete or without permission', () => {
    const cdn = { ...permitted, src: 'https://a.espncdn.com/i/headshots/nba/players/full/2490149.png' }
    const otherAthlete = { ...permitted, subject: { provider: 'espn', id: '1' } as const }
    const unverified = { ...permitted, permission: { ...permitted.permission, status: 'unverified' as const } }
    for (const asset of [cdn, otherAthlete, unverified]) {
      const view = render(<PlayerHeadshot identity={identity} name="CJ McCollum" context="team-roster" asset={asset} />)
      expect(view.container.querySelector('img')).toBeNull()
      view.unmount()
    }
  })
  test('a verified, permitted local asset renders lazily in lists and falls back to initials when broken', () => {
    const view = render(<PlayerHeadshot identity={identity} name="CJ McCollum" context="team-roster" asset={permitted} />)
    const img = view.container.querySelector('img')!
    expect(img).toHaveAttribute('src', permitted.src)
    expect(img).toHaveAttribute('loading', 'lazy')
    expect(img).toHaveAttribute('alt', '')
    fireEvent.error(img)
    expect(view.container.querySelector('img')).toBeNull()
    expect(view.container.querySelector('[data-headshot="initials"]')).toHaveTextContent('CM')
  })
})

test('every roster-page player shows an avatar beside the visible name', () => {
  const players = [{ id: '1', name: 'Alpha Guard', team: 'ATL', position: 'G' }, { id: '2', name: 'Beta Center', team: 'ATL', position: 'C' }]
  const view = render(<TeamRoster team="ATL" players={players} snapshot={{ season: 2027, retrievedAt: new Date().toISOString() }} games={[]} />)
  const rows = view.container.querySelectorAll('[data-roster-player]')
  expect(rows).toHaveLength(2)
  rows.forEach((row) => expect(row.querySelector('[data-headshot="initials"]')).toBeInTheDocument())
  expect(screen.getByText('Alpha Guard')).toBeInTheDocument()
})

test('profile: no Recent games section, and Choose a completed game sits directly after Last 3 Games vs Opponent', () => {
  const profile = { status: 'unavailable', reason: 'context_required', identity, game: null } as unknown as PlayerProfile
  const opponent = opponentByAbbreviation('BKN')!
  const view = render(<PlayerProfileView profile={profile} matchup={{
    view: { status: 'artifact_unavailable', opponent },
    selection: { opponent, basis: 'requested', team: 'ATL', rejected: null }, params: [],
  }} />)
  expect(screen.queryByText(/Recent games/)).not.toBeInTheDocument()
  const matchup = screen.getByRole('heading', { name: /Last 3 Games vs\. Brooklyn Nets/ }).closest('section')!
  const chooser = screen.getByRole('heading', { name: 'Choose a completed game' }).closest('section')!
  expect(matchup.nextElementSibling).toBe(chooser)
  expect(view.container.querySelector('[data-headshot="initials"]')).toBeInTheDocument()
})

test('the committed registry is empty: no photo is active before human approval', () => {
  expect(jest.requireActual('@/data/athleteImages.json')).toEqual([])
})

test('with the committed registry no roster shows a photo-credit line', () => {
  const view = render(<PhotoCredits players={[{ id: '1966', name: 'LeBron James' }]} context="team-roster" />)
  expect(view.container).toBeEmptyDOMElement()
})
