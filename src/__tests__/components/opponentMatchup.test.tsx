import fs from 'node:fs'
import path from 'node:path'
import { render, screen, within } from '@testing-library/react'
import { OpponentMatchup } from '@/components/players/OpponentMatchup'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import { opponentByAbbreviation, type MatchupCoverage, type MatchupObservation, type MatchupView, type OpponentSelection } from '@/lib/courtgeekMatchups'

jest.mock('next/navigation', () => ({ useRouter: () => ({ back: jest.fn() }), useSearchParams: () => new URLSearchParams() }))
const opponent = opponentByAbbreviation('BOS')!
const coverage: MatchupCoverage = { seasons: [2025, 2026, 2027], currentSeason: 2027, currentSeasonInProgress: true, unavailableGames: 0, identityOmissions: 0, pendingGames: 0 }
const selection: OpponentSelection = { opponent, basis: 'requested', team: 'SAC', rejected: null }
const o = (game_id: string, date_utc: string, over: Partial<MatchupObservation> = {}): MatchupObservation => ({ game_id, date_utc, season: 2026, season_type: 2, team_espn_id: '23', minutes: 30, pts: 10, reb: 5, ast: 3, source_hash: 'h', ...over })
const observed = (observations: MatchupObservation[], meetings = observations.length, cov = coverage): MatchupView => ({ status: 'observed', opponent, playerName: 'P', meetings, observations, coverage: cov, generatedAt: '2026-11-05T00:00:00Z' })
const show = (view: MatchupView, sel = selection, params: ReadonlyArray<readonly [string, string]> = []) =>
  render(<OpponentMatchup view={view} selection={sel} action="/players/espn/100" params={params} />)
const rows = () => screen.getAllByRole('row').slice(1)

test('titles the section and shows latest 3 of 5, newest first, with team then', () => {
  show(observed([o('g3', '2026-03-01T20:00:00Z'), o('g2', '2025-03-25T02:00:00Z', { season: 2025 }), o('g1', '2024-12-22T01:00:00Z', { season: 2025, team_espn_id: '4' })], 5))
  expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Last 3 Games vs. Boston Celtics')
  expect(screen.getByText(/Latest 3 of 5 recorded played meetings\./)).toHaveTextContent('Spans 2 seasons: 2024–25, 2025–26.')
  expect(rows().map(r => within(r).getAllByRole('cell')[1].textContent)).toEqual(['SAC', 'SAC', 'CHI'])
  expect(within(rows()[0]).getByRole('link')).toHaveTextContent('Mar 1, 2026')
  expect(screen.getByText(/^Source: ESPN game summaries\. Recorded coverage only, not career totals\./)).toBeVisible()
  expect(screen.getByText(/ESPN game summaries/)).toBeInTheDocument()
})

test.each([[2], [1]])('%i meetings render without padding', n => {
  show(observed([o('a', '2026-03-01T20:00:00Z'), o('b', '2026-02-01T20:00:00Z')].slice(0, n)))
  expect(rows()).toHaveLength(n)
  expect(screen.getByText(new RegExp(`^${n} recorded played meeting`))).toBeInTheDocument()
})

test('statistics are accurate, null is a dash and zero is zero', () => {
  show(observed([o('a', '2026-03-01T20:00:00Z', { minutes: 23.5, pts: 17, reb: null, ast: 0 })]))
  expect(within(rows()[0]).getAllByRole('cell').slice(2).map(c => c.textContent)).toEqual(['23.5', '17', '—', '0'])
})

test('zero meetings explains itself and is not a claim about the career', () => {
  show({ status: 'no_recorded_meetings', opponent, coverage, generatedAt: 'x' })
  expect(screen.getByRole('status')).toHaveTextContent('recorded within available coverage')
  expect(screen.getByRole('status')).toHaveTextContent('does not mean the player has never faced them')
  expect(screen.queryByRole('table')).toBeNull()
})

test('known gaps disclose an incomplete record, and in-progress is stated', () => {
  show(observed([o('a', '2026-03-01T20:00:00Z')], 1, { ...coverage, unavailableGames: 2, identityOmissions: 1 }))
  const note = document.querySelector('[data-coverage-gaps]')!
  expect(note).toHaveTextContent('Historical record incomplete')
  expect(note).toHaveTextContent('2 BOS games have no ESPN player data')
  expect(note).toHaveTextContent('1 BOS game omits an unidentified, non-playing source line')
  expect(screen.getByText(/2026–27 in progress/)).toBeInTheDocument()
})

test('an unavailable artifact shows its own state and no statistics', () => {
  show({ status: 'artifact_unavailable', opponent })
  expect(screen.getByRole('status')).toHaveTextContent('Matchup data unavailable')
  expect(screen.queryByRole('table')).toBeNull()
})

test('the opponent form offers all 30 and carries other parameters, not vs', () => {
  show(observed([o('a', '2026-03-01T20:00:00Z')]), selection, [['game', '1'], ['team', '2'], ['games', '5']])
  const select = screen.getByLabelText('Opponent') as HTMLSelectElement
  expect(select.options).toHaveLength(30)
  expect(select.value).toBe('BOS')
  const form = select.closest('form')!
  expect(form).toHaveAttribute('action', '/players/espn/100#opponent-matchup')
  expect(form.method).toBe('get')
  const hidden = [...form.querySelectorAll('input[type=hidden]')].map(i => [(i as HTMLInputElement).name, (i as HTMLInputElement).value])
  expect(hidden).toEqual([['game', '1'], ['team', '2'], ['games', '5']])
})

test('default and invalid selections are labeled', () => {
  show({ status: 'artifact_unavailable', opponent }, { opponent, basis: 'initial', team: null, rejected: '<b>' })
  expect(screen.getByRole('alert')).toHaveTextContent('“<b>” is not a known NBA team code')
  expect(screen.getByText(/Browsing default, not a scheduled matchup/)).toBeInTheDocument()
})

test('the next-scheduled default does not claim the current roster', () => {
  show(observed([o('a', '2026-03-01T20:00:00Z')]), { opponent, basis: 'next_scheduled', team: 'NY', rejected: null })
  expect(screen.getByText(/next scheduled opponent of NY/)).toHaveTextContent('does not confirm their current roster')
})

test('wide tables scroll inside their card and tap targets stay large', () => {
  show(observed([o('a', '2026-03-01T20:00:00Z')]))
  expect(screen.getByRole('region', { name: /Latest recorded/ }).className).toContain('overflow-x-auto')
  expect(screen.getByRole('button', { name: 'View' }).className).toContain('min-h-[44px]')
  expect(screen.getByLabelText('Opponent').className).toContain('min-h-[44px]')
})

test('no client boundary: the matchup code stays on the server', () => {
  for (const file of ['src/components/players/OpponentMatchup.tsx', 'src/lib/courtgeekMatchups.ts', 'src/app/(app)/players/[provider]/[id]/page.tsx']) {
    expect(fs.readFileSync(path.join(process.cwd(), file), 'utf8')).not.toMatch(/['"]use client['"]/)
  }
})

describe('profile heading without a game', () => {
  const profile = { identity: { provider: 'espn', id: '100' }, status: 'unavailable', reason: 'context_required', game: null } as const
  const matchup = (view: MatchupView) => ({ view, selection, params: [] })

  test('names the player from the matchup record and keeps the game prompt', () => {
    render(<PlayerProfileView profile={profile} matchup={matchup(observed([o('a', '2026-03-01T20:00:00Z')]))} />)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('P')
    expect(screen.queryByText('Player profile unavailable')).toBeNull()
    expect(screen.getByText('Choose a completed game')).toBeInTheDocument()
    expect(document.getElementById('opponent-matchup')).toHaveClass('scroll-mt-20')
  })

  test.each([
    ['no recorded meeting', { status: 'no_recorded_meetings', opponent, coverage, generatedAt: 'x' } as MatchupView],
    ['an unavailable artifact', { status: 'artifact_unavailable', opponent } as MatchupView],
  ])('with no name anywhere and %s, the heading stays unavailable', (_, view) => {
    render(<PlayerProfileView profile={profile} matchup={matchup(view)} />)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Player profile unavailable')
  })
})

describe('anchor after an opponent change', () => {
  const scroll = jest.fn()
  beforeEach(() => { scroll.mockClear(); Element.prototype.scrollIntoView = scroll })
  afterEach(() => { window.location.hash = '' })

  test('scrolls to the section only when the URL names it', () => {
    show(observed([o('a', '2026-03-01T20:00:00Z')]))
    expect(scroll).not.toHaveBeenCalled()
  })
  test('scrolls once when the fragment is present', () => {
    window.location.hash = '#opponent-matchup'
    show(observed([o('a', '2026-03-01T20:00:00Z')]))
    expect(scroll).toHaveBeenCalledTimes(1)
  })
})
