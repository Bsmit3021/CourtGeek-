import { rosterIdentity } from '@/lib/courtgeekRosterIndex'
import { fireEvent, render, screen } from '@testing-library/react'
import { AthletePortrait } from '@/components/players/AthletePortrait'
import { PlayerName } from '@/components/players/PlayerName'
import { PlayerBoxScores } from '@/components/players/PlayerBoxScores'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import PlayerLoading from '@/app/(app)/players/[provider]/[id]/loading'
import type { AthleteImageAsset } from '@/lib/athleteIdentity'
import type { PlayerProfile } from '@/lib/playerProfile'

jest.mock('next/navigation', () => ({ useRouter: () => ({ back: jest.fn() }), useSearchParams: () => new URLSearchParams() }))
const identity = { provider: 'espn', id: '900000001' } as const
const available: PlayerProfile = {
  identity, status: 'available',
  game: { id: '401859967', date: '2026-06-14T00:30:00Z', away: 'NY', home: 'SA', awayScore: 94, homeScore: 90, archivePublishedAt: '2026-10-05T19:33:25Z', team: { id: '18', gameReportedName: 'New York Knicks', franchise: { abbreviation: 'NY', name: 'New York Knicks', href: '/teams/NY' } } },
  labels: ['PTS', 'REB', 'AST', 'FG'],
  player: { id: identity.id, provider: 'espn', name: 'QA Guard', shortName: 'Q. Guard', jersey: '11', position: 'G', starter: true, didNotPlay: false, reason: null, stats: { PTS: '29', REB: '0', FG: '10-22' } },
}

test('renders a name, one game line, missing cells and explicit broader coverage', () => {
  render(<PlayerProfileView profile={available} />)
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('QA Guard')
  expect(screen.getByText('29')).toBeInTheDocument()
  expect(screen.getByText('0', { exact: true })).toBeInTheDocument()
  // Scoped to the game line: AST and the 4th label are the two missing cells.
  const gameLine = document.querySelector('section[aria-labelledby="profile-stats"]')!
  expect([...gameLine.querySelectorAll('*')].filter(n => n.textContent === '—' && n.children.length === 0)).toHaveLength(2)
  // Estimates come only from a published projection passed in; none here.
  expect(document.querySelector('section[aria-labelledby="profile-next-forecast"]')).toBeNull()
  expect(screen.getAllByText('Unavailable')).toHaveLength(3)
  const source = screen.getByText(/their update time is unavailable/).closest('details')!
  expect(source.open).toBe(false)
  expect(source).toHaveTextContent('Season & career coverage')
  expect(screen.getByText('Source: ESPN final game summary. This game only.')).toBeInTheDocument()
  expect(document.body.textContent).not.toMatch(/athlete ID|900000001/i)
  expect(screen.getByText(/Results archive published Oct 5, 2026/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Game box score' })).toHaveAttribute('href', '/games/401859967#player-box-scores')
  // The one image is the player's headshot.
  expect(Array.from(document.querySelectorAll('img'), (img) => img.getAttribute('src')))
    .toEqual(['https://a.espncdn.com/i/headshots/nba/players/full/900000001.png'])
})

test('a missing box score never pretends to identify a player', () => {
  render(<PlayerProfileView profile={{ identity, status: 'unavailable', reason: 'box_score_unavailable', game: { ...available.game!, team: { ...available.game!.team, gameReportedName: null } } }} />)
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Player profile unavailable')
  expect(screen.getByRole('status')).toHaveTextContent('ESPN player box score is unavailable')
  expect(screen.queryByText('QA Guard')).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Return to the game →' })).toHaveAttribute('href', '/games/401859967#player-box-scores')
})

test('DNP retains identity and reason without a statistics panel', () => {
  render(<PlayerProfileView profile={{ ...available, player: { ...available.player, didNotPlay: true, reason: 'DNP-COACH DECISION', stats: {} } }} />)
  expect(screen.getByText('DNP-COACH DECISION')).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Single-game statistics' })).not.toBeInTheDocument()
})

test('links both leaders and box-score names to the same provider-qualified profile', () => {
  render(<PlayerBoxScores gameDate={available.game!.date} box={{ gameId: '401859967', teams: [{ teamId: '18', abbreviation: 'NY', displayName: 'New York Knicks', logo: null, labels: available.labels, players: [available.player], totals: {}, leaders: [{ label: 'Points', player: 'Q. Guard', fullName: available.player.name, identity, value: '29' }] }] }} />)
  const links = screen.getAllByRole('link', { name: 'QA Guard' })
  expect(links).toHaveLength(2)
  links.forEach(link => expect(link).toHaveAttribute('href', '/players/espn/900000001?game=401859967&team=18'))
})

test('keeps unknown IDs visible without making guessed links', () => {
  render(<PlayerName identity={null} gameId="401859967" teamId="18" name="Visible Name" />)
  expect(screen.getByText('Visible Name')).toBeInTheDocument()
  expect(screen.queryByRole('link')).not.toBeInTheDocument()
})

test('a previously permitted image falls back cleanly if it cannot load', () => {
  const asset: AthleteImageAsset = { provider: 'espn', subject: identity, src: '/athletes/test.webp', provenance: { sourceUrl: 'https://www.espn.com/test', verifiedAt: '2026-10-06T00:00:00Z' }, permission: { status: 'permitted', basis: 'Fixture permission', reference: 'fixture', verifiedAt: '2026-10-06T00:00:00Z' }, displayContexts: ['player-profile'] }
  const { container } = render(<AthletePortrait identity={identity} name="QA Guard" jersey="11" asset={asset} />)
  const img = container.querySelector('img')!
  fireEvent.error(img)
  expect(container.querySelector('img')).toBeNull()
  expect(screen.getByText('QG')).toBeInTheDocument()
  expect(screen.getByText('#11')).toBeInTheDocument()
})

test('announces player loading without invented values', () => {
  render(<PlayerLoading />)
  expect(screen.getByRole('status')).toHaveTextContent('Loading player game line…')
  expect(screen.getByLabelText('Loading player profile')).toHaveAttribute('aria-busy', 'true')
})

test.each([
  { id: '25', reported: 'Seattle SuperSonics', normalized: 'Oklahoma City Thunder', abbreviation: 'OKC' },
  { id: '17', reported: 'New Jersey Nets', normalized: 'Brooklyn Nets', abbreviation: 'BKN' },
  { id: '3', reported: 'New Orleans Hornets', normalized: 'New Orleans Pelicans', abbreviation: 'NO' },
])('labels the game-reported $reported separately from the franchise reference', ({ id, reported, normalized, abbreviation }) => {
  render(<PlayerProfileView profile={{ ...available, game: { ...available.game!, date: '2003-10-31T00:30:00Z', team: { id, gameReportedName: reported, franchise: { name: normalized, abbreviation, href: `/teams/${abbreviation}` } } } }} />)
  expect(screen.getByText(`Game-reported team · ${reported}`)).toBeInTheDocument()
  expect(screen.getByText(/^Franchise reference ·/)).toHaveTextContent(normalized)
  expect(screen.getByRole('link', { name: normalized })).toHaveAttribute('href', `/teams/${abbreviation}`)
  expect(screen.getByText(/^Game-reported team/)).not.toHaveTextContent(normalized)
  expect(screen.getByText(/^Score matchup uses normalized franchise codes\./).closest('details')!.open).toBe(false)
})

test('an unavailable game name stays unavailable beside a labeled modern franchise reference', () => {
  render(<PlayerProfileView profile={{ ...available, game: { ...available.game!, team: { id: '25', gameReportedName: null, franchise: { name: 'Oklahoma City Thunder', abbreviation: 'OKC', href: '/teams/OKC' } } } }} />)
  expect(screen.getByText('Game-reported team · Unavailable')).toBeInTheDocument()
  expect(screen.getByText(/^Game-reported team/)).not.toHaveTextContent('Oklahoma City Thunder')
  expect(screen.getByText(/^Franchise reference ·/)).toHaveTextContent('Oklahoma City Thunder')
})

describe('roster-backed identity', () => {
  const NOW = new Date('2026-11-06T12:00:00Z')
  const index = { season: 2027, retrievedAt: '2026-11-06T05:00:00Z', players: [{ id: '3102531', name: 'Kristaps Porzingis', team: 'GS', position: 'C' }] }
  const identity = { provider: 'espn', id: '3102531' } as const
  const profile = { identity, status: 'unavailable', reason: 'context_required', game: null } as any
  const roster = rosterIdentity(index, '3102531', NOW)
  const unobserved = { status: 'athlete_unobserved', window: 10, artifact: {}, history: null } as any
  const page = (props: object) => render(<PlayerProfileView profile={profile} history={unobserved} {...props} />)

  test('shows name, team, position and source, never the provider ID, with no invented stats or participation', () => {
    page({ roster })
    expect(screen.getByRole('heading', { level: 1, name: 'Kristaps Porzingis' })).toBeInTheDocument()
    expect(screen.queryByText('Player profile unavailable')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Golden State Warriors' })).toHaveAttribute('href', '/teams/GS')
    expect(screen.getByText('Position C')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('3102531')
    expect(document.querySelector('[data-roster-source]')).toHaveTextContent('Source: ESPN roster, last changed Nov 6, 2026.')
    expect(screen.getByText(/does not show who is active, starts or has played/).closest('details')!.open).toBe(false)
    expect(screen.getByText('GS (roster-listed)')).toBeInTheDocument()
    expect(screen.queryByText(/Starter|Bench/)).not.toBeInTheDocument()
    expect(screen.queryByText('0')).not.toBeInTheDocument()
  })
  test('an old-season snapshot keeps the name but not a current team', () => {
    page({ roster: rosterIdentity(index, '3102531', new Date('2027-07-02T00:00:00Z')) })
    expect(screen.getByRole('heading', { level: 1, name: 'Kristaps Porzingis' })).toBeInTheDocument()
    expect(screen.getByText(/roster snapshot is from another season/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Golden State Warriors' })).not.toBeInTheDocument()
    expect(screen.queryByText('Position C')).not.toBeInTheDocument()
  })
  test('an old snapshot in the same season is disclosed', () => {
    page({ roster: rosterIdentity(index, '3102531', new Date('2026-11-20T00:00:00Z')) })
    expect(screen.getByText(/The team may be out of date/)).toBeInTheDocument()
  })
  test('a genuinely unknown athlete stays unavailable', () => {
    expect(rosterIdentity(index, '1', NOW)).toBeNull()
    page({ roster: null })
    expect(screen.getByRole('heading', { level: 1, name: 'Player profile unavailable' })).toBeInTheDocument()
  })
  test('published history keeps its name and also shows the labelled roster listing', () => {
    const history = { status: 'no_completed_appearances', window: 10, artifact: { generated_at: '2026-11-05T00:00:00Z' }, history: {
      identity: { provider: 'espn', athlete_id: '3102531', display_name: 'History Name', short_name: null, guid: null },
      window: 10, basis: 'observed', completed_observations: 0, dnp_games: 0, truncated: false, observations: [],
    } } as any
    page({ roster, history })
    expect(screen.getByRole('heading', { level: 1, name: 'History Name' })).toBeInTheDocument()
    expect(screen.getByText(/Roster-listed team/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Golden State Warriors' })).toHaveAttribute('href', '/teams/GS')
  })
  test('matchup history without recent history still names by roster and shows its rows', () => {
    const view = { status: 'observed', opponent: { abbreviation: 'BOS', espnId: '2', name: 'Boston Celtics' }, playerName: 'Matchup Name', meetings: 1,
      observations: [{ game_id: '401', date_utc: '2026-03-01T20:00:00Z', season: 2026, season_type: 2, team_espn_id: '9', minutes: 30, pts: 21, reb: 5, ast: 4, source_hash: 'h' }],
      coverage: { seasons: [2026], currentSeason: 2027, currentSeasonInProgress: true, unavailableGames: 0, identityOmissions: 0, pendingGames: 0 }, generatedAt: '2026-11-05T00:00:00Z' }
    page({ roster, matchup: { view, selection: { opponent: view.opponent, basis: 'requested', team: null, rejected: null }, params: [] } })
    expect(screen.getByRole('heading', { level: 1, name: 'Kristaps Porzingis' })).toBeInTheDocument()
    expect(screen.getByText('21')).toBeInTheDocument()
  })
  test('matchup name still serves an athlete on no roster', () => {
    const view = { status: 'observed', opponent: { abbreviation: 'BOS', espnId: '2', name: 'Boston Celtics' }, playerName: 'Former Player', meetings: 1,
      observations: [{ game_id: '401', date_utc: '2026-03-01T20:00:00Z', season: 2026, season_type: 2, team_espn_id: '9', minutes: 30, pts: 21, reb: 5, ast: 4, source_hash: 'h' }],
      coverage: { seasons: [2026], currentSeason: 2027, currentSeasonInProgress: true, unavailableGames: 0, identityOmissions: 0, pendingGames: 0 }, generatedAt: '2026-11-05T00:00:00Z' }
    page({ roster: null, matchup: { view, selection: { opponent: view.opponent, basis: 'requested', team: null, rejected: null }, params: [] } })
    expect(screen.getByRole('heading', { level: 1, name: 'Former Player' })).toBeInTheDocument()
  })
})

test('a profile gathers its source notes into one closed disclosure', () => {
  const freshness = { status: 'checked' as const, published_at: '2026-10-28T07:40:00Z', latest_game_at: '2026-10-12T23:00:00Z', checked_at: null }
  const view = render(<PlayerProfileView profile={available} freshness={freshness}
    props={{ games: [], dnpGames: 0, opponent: { abbreviation: 'BOS', name: 'Boston Celtics' }, h2h: null }} />)
  const notes = Array.from(view.container.querySelectorAll('details')).filter((d) => d.querySelector('summary')!.textContent === 'Source information')
  expect(notes).toHaveLength(1)
  expect(notes[0].open).toBe(false)
  expect(notes[0]).toHaveTextContent('That does not confirm every game is included.')
})
