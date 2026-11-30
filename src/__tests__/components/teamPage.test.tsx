import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import TeamPage, { generateStaticParams } from '@/app/(app)/teams/[abbr]/page'
import { TeamRecord } from '@/components/teams/TeamRecord'
import { TeamRoster } from '@/components/teams/TeamRoster'
import { TeamSchedule } from '@/components/schedule/TeamSchedule'
import { useLiveScores } from '@/components/live/LiveScores'
import { getRosterIndex } from '@/lib/courtgeekRosterIndex'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import { nextScheduledGame, teamSeasonSchedule, type TeamScheduleGame } from '@/lib/teamSchedule'

jest.mock('next/navigation', () => ({
  useRouter: () => ({ back: jest.fn() }), notFound: () => { throw new Error('not found') },
  useSearchParams: () => new URLSearchParams(),
}))
jest.mock('@/components/live/LiveScores', () => ({ useLiveScores: jest.fn(() => ({})) }))

const NOW = Date.parse('2026-11-06T12:00:00Z')
const realFetch = global.fetch
const snapshot = (at = NOW, season = 2027) => ({ status: 'ok', season, seasonLabel: '2026-27', fetchedAt: new Date(at).toISOString(), providerTimestamp: new Date(at).toISOString(),
  teams: [{ abbreviation: 'BOS', espnTeamId: '2', conference: 'East', wins: 6, losses: 2, winPct: 0.75, conferenceRank: 3 }] })
const answer = (body: unknown) => jest.fn().mockResolvedValue({ ok: true, json: async () => body }) as any
beforeEach(() => { jest.spyOn(Date, 'now').mockReturnValue(NOW); jest.mocked(useLiveScores).mockReturnValue({}) })
afterEach(() => { global.fetch = realFetch; jest.restoreAllMocks() })

const final = (over: object = {}): any => ({ id: 'f', date: '2026-10-20T23:00:00Z', season: 2027, type: 2, home: 'DET', away: 'BOS', home_id: 8, away_id: 2, home_score: 121, away_score: 113, ot: 0, venue: null, neutral: false, ...over })
const forecast = (id: string, date: string): any => ({ game_id: id, date_utc: date, venue: null, neutral_site: false, p_home: 0.6, p_away: 0.4, exp_home_score: 110, exp_away_score: 105, exp_total: 215,
  home: { team_id: 2, name: 'Boston Celtics', abbreviation: 'BOS', logo: null }, away: { team_id: 18, name: 'New York Knicks', abbreviation: 'NY', logo: null } })
const build = (archive: any[], forecasts: any[]) => teamSeasonSchedule({ archive, forecasts, teamId: 2, season: 2027, opponentMeta: () => ({ name: 'Detroit Pistons', logo: null }) })

describe('teamSeasonSchedule', () => {
  test('filters to this season, this team and counted game types', () => {
    const rows = build([final(), final({ id: 'old', season: 2026 }), final({ id: 'pre', type: 1 }), final({ id: 'other', home_id: 5, away_id: 6 })], [])
    expect(rows.map(r => r.id)).toEqual(['f'])
  })
  test('upcoming first by date, then results newest first; a final replaces its forecast', () => {
    const rows = build([final(), final({ id: 'later', date: '2026-10-25T23:00:00Z' }), final({ id: 'both', date: '2026-10-22T23:00:00Z' })],
      [forecast('b', '2026-11-09T00:00:00Z'), forecast('a', '2026-11-07T00:00:00Z'), forecast('both', '2026-10-22T23:00:00Z')])
    expect(rows.map(r => r.id)).toEqual(['a', 'b', 'later', 'both', 'f'])
    expect(rows.find(r => r.id === 'both')!.result).not.toBeNull()
  })
  test('scores are the team’s own side', () => {
    expect(build([final()], [])[0].result).toEqual({ teamScore: 113, opponentScore: 121, overtime: 0 })
  })
  test('next game skips tipped games, and is null with none published', () => {
    const rows = build([final()], [forecast('a', '2026-11-06T00:00:00Z'), forecast('b', '2026-11-07T00:00:00Z')])
    expect(nextScheduledGame(rows, NOW)?.id).toBe('b')
    expect(nextScheduledGame(build([final()], []), NOW)).toBeNull()
  })
})

describe('TeamSchedule statuses', () => {
  const rows = build([final()], [forecast('sched', '2026-11-07T00:00:00Z'), forecast('live', '2026-11-06T11:00:00Z'), forecast('gone', '2026-11-05T00:00:00Z')])
  const show = () => { if (!window.location.pathname.startsWith('/teams/BOS')) window.history.replaceState(null, '', '/teams/BOS'); return render(<TeamSchedule games={rows} team="BOS" season={2027} generatedAt={null} />) }
  const row = (view: ReturnType<typeof render>, id: string) => view.container.querySelector(`[data-game-id="${id}"]`) as HTMLElement

  test('scheduled, live, final, and past with no result, each honest, each linking to its game', () => {
    jest.mocked(useLiveScores).mockReturnValue({ live: { id: 'live', state: 'in', completed: false, period: 3, displayClock: '5:30', homeScore: 70, awayScore: 66 } } as any)
    const view = show()
    expect(row(view, 'sched')).toHaveTextContent('Home · scheduled')
    expect(row(view, 'sched')).toHaveTextContent('BOS win chance')
    expect(row(view, 'live')).toHaveTextContent(/Home · Live .*5:30/)
    expect(row(view, 'live')).toHaveTextContent('70–66')
    expect(row(view, 'live')).not.toHaveTextContent('win chance')
    expect(row(view, 'gone')).toHaveTextContent('Result not yet published')
    expect(row(view, 'gone')).not.toHaveTextContent('Final')
    expect(row(view, 'f')).toHaveTextContent('Away · Final')
    expect(row(view, 'f')).toHaveTextContent('L 113–121')
    expect(within(row(view, 'f')).getByRole('link')).toHaveAttribute('href', '/games/f')
    expect(within(row(view, 'sched')).getByRole('link', { name: /Open matchup: BOS vs/ })).toHaveAttribute('href', '/games/sched')
  })
  test('a confirmed feed final shows the feed score; a postponed game is not final', () => {
    jest.mocked(useLiveScores).mockReturnValue({
      live: { id: 'live', state: 'post', completed: true, period: 4, displayClock: '0:00', homeScore: 100, awayScore: 90 },
      sched: { id: 'sched', state: 'post', completed: false, period: null, displayClock: null, homeScore: null, awayScore: null },
    } as any)
    const view = show()
    expect(row(view, 'live')).toHaveTextContent('Home · Final')
    expect(row(view, 'live')).toHaveTextContent('100–90')
    expect(row(view, 'sched')).toHaveTextContent('Status unavailable')
    expect(row(view, 'sched')).not.toHaveTextContent('Final')
  })
  test('the status filter reaches results in one step, and is restored from the URL', () => {
    window.history.replaceState(null, '', '/teams/BOS?scheduleStatus=results')
    const view = show()
    expect(screen.getByLabelText('Schedule status')).toHaveValue('results')
    expect(view.container.querySelectorAll('[data-game-id]')).toHaveLength(1)
    expect(row(view, 'f')).toHaveTextContent('L 113–121')
    window.history.replaceState(null, '', '/teams/BOS')
  })
  test('only unplayed games go to the existing score feed', () => {
    show()
    expect(jest.mocked(useLiveScores).mock.calls[0][0].map(g => g.id)).toEqual(['gone', 'live', 'sched'])
  })
})

describe('TeamRecord', () => {
  test('shows actual record, provider rank, season, source and time', async () => {
    global.fetch = answer(snapshot())
    render(<TeamRecord abbreviation="BOS" />)
    await waitFor(() => expect(screen.getByText('6–2')).toBeInTheDocument())
    expect(screen.getByText('#3 East')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(/2026-27 season, observed standings from ESPN, last retrieved Nov 6/)
    expect(screen.getByRole('status')).not.toHaveTextContent('Stale')
  })
  test('stale keeps the record and says so', async () => {
    global.fetch = answer(snapshot(NOW - 3_600_000))
    render(<TeamRecord abbreviation="BOS" />)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Stale'))
    expect(screen.getByText('6–2')).toBeInTheDocument()
  })
  test.each([
    ['failure', () => jest.fn().mockRejectedValue(new Error('x')) as any],
    ['last season', () => answer(snapshot(NOW, 2026))],
  ])('%s shows unavailable, never a zero', async (_, make) => {
    global.fetch = make()
    render(<TeamRecord abbreviation="BOS" />)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('No earlier season'))
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThan(0)
    expect(screen.queryByText(/0–0/)).not.toBeInTheDocument()
  })
})

describe('TeamRecord form', () => {
  test('shows ESPN’s last ten and streak, and a dash where none is published', async () => {
    const body = snapshot()
    body.teams = [{ ...body.teams[0], lastTen: { wins: 7, losses: 3 }, streak: -2 } as any]
    global.fetch = answer(body)
    const view = render(<TeamRecord abbreviation="BOS" />)
    await waitFor(() => expect(screen.getByText('7–3')).toBeInTheDocument())
    expect(screen.getByText('Lost 2')).toBeInTheDocument()
    view.unmount()
    global.fetch = answer(snapshot())
    render(<TeamRecord abbreviation="BOS" />)
    await waitFor(() => expect(screen.getByText('6–2')).toBeInTheDocument())
    expect(screen.getAllByText('—')).toHaveLength(2)
  })
})

describe('TeamRoster', () => {
  const players = [{ id: '2', name: 'Zed', team: 'BOS', position: null }, { id: '1', name: 'Amy', team: 'BOS', position: 'G' }]
  const fresh = { season: 2027, retrievedAt: '2026-11-06T05:00:00Z' }
  const links = () => screen.getAllByRole('link') as HTMLAnchorElement[]
  test('sorted by name, with position, disclaimer and next-opponent links', () => {
    render(<TeamRoster team="BOS" players={players} snapshot={fresh} games={build([], [forecast('g1', '2026-11-07T00:00:00Z')])} />)
    expect(links()[0]).toHaveTextContent('Amy')
    expect(links()[0]).toHaveAttribute('href', '/players/espn/1?vs=NY&from=g1')
    // Without published statistics every figure is a dash, and there is nothing to sort.
    const rows = screen.getAllByRole('row')
    expect(within(rows[0]).getAllByRole('columnheader').map(c => c.textContent)).toEqual(['Player', 'GP', 'MIN', 'PTS', 'REB', 'AST'])
    expect(within(rows[1]).getAllByRole('cell').map(c => c.textContent)).toEqual(['—', '—', '—', '—', '—'])
    expect(screen.getByText(/Player statistics are unavailable/)).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).toBeNull()
    expect(screen.queryByText(/ESPN 1/)).toBeNull()
    expect(screen.getByText(/does not show who is available, starts or plays/)).toBeInTheDocument()
  })
  test('shows recent averages and sorts by them, missing values last', () => {
    const stat = (average: number | null) => ({ average, sample: average === null ? 0 : 12 })
    const form = (pts: number) => ({ games: 12, completed: 12, min: stat(30), pts: stat(pts), reb: stat(5), ast: stat(null), over: {} as any })
    render(<TeamRoster team="BOS" players={[...players, { id: '3', name: 'Cal', team: 'BOS', position: 'F' }]} snapshot={fresh} games={[]}
      forms={{ '1': form(8.25), '2': form(21) }} />)
    expect(screen.getByText(/last 20 completed appearances this season/)).toBeInTheDocument()
    const names = () => links().map(link => link.getAttribute('data-roster-player'))
    expect(names()).toEqual(['1', '3', '2'])
    fireEvent.change(screen.getByRole('combobox', { name: 'Sort players by' }), { target: { value: 'pts' } })
    expect(names()).toEqual(['2', '1', '3'])
    const cells = within(screen.getAllByRole('row')[1]).getAllByRole('cell').map(c => c.textContent)
    expect(cells).toEqual(['12', '30.0', '21.0', '5.0', '—'])
    expect(within(screen.getAllByRole('row')[3]).getAllByRole('cell').map(c => c.textContent)).toEqual(['—', '—', '—', '—', '—'])
  })
  test('with no next game, links carry no opponent', () => {
    render(<TeamRoster team="BOS" players={players} snapshot={fresh} games={[] as TeamScheduleGame[]} />)
    expect(links()[0]).toHaveAttribute('href', '/players/espn/1')
  })
  test('another season and a missing index show no roster; old snapshot is disclosed', () => {
    const a = render(<TeamRoster team="BOS" players={players} snapshot={{ season: 2026, retrievedAt: '2026-05-01T00:00:00Z' }} games={[]} />)
    expect(screen.getByText(/from another season/)).toBeInTheDocument()
    expect(screen.queryByRole('link')).toBeNull()
    a.unmount()
    const b = render(<TeamRoster team="BOS" players={[]} snapshot={null} games={[]} />)
    expect(screen.getByText(/unavailable in this publication/)).toBeInTheDocument()
    b.unmount()
    render(<TeamRoster team="BOS" players={players} snapshot={{ season: 2027, retrievedAt: '2026-10-01T00:00:00Z' }} games={[]} />)
    expect(screen.getByText(/It may be out of date/)).toBeInTheDocument()
  })
  test('every franchise has its roster in the committed index', () => {
    const index = getRosterIndex()!
    for (const team of MATCHUP_OPPONENTS) expect(index.players.filter(p => p.team === team.abbreviation).length).toBeGreaterThanOrEqual(10)
  })
})

describe('the team page', () => {
  beforeEach(() => { global.fetch = answer(snapshot()) })
  test('generates all 30 franchises', () => {
    expect(generateStaticParams().map(p => p.abbr).sort()).toEqual(MATCHUP_OPPONENTS.map(t => t.abbreviation).sort())
  })
  test('has the new sections, and the removed ones are absent', async () => {
    const view = render(await TeamPage({ params: Promise.resolve({ abbr: 'BOS' }) }))
    await act(async () => {})
    for (const name of ['Boston Celtics', 'Team schedule', 'Current roster']) expect(screen.getByRole('heading', { name })).toBeInTheDocument()
    for (const name of ['Current record', 'Season performance', 'Season projection']) expect(screen.getByRole('heading', { name })).toBeInTheDocument()
    for (const label of ['Points per game', 'Home record', 'Playoff chance', 'Play-in chance', 'Conference title', 'NBA title']) expect(screen.getByText(label)).toBeInTheDocument()
    expect(view.container.querySelector('#team-projection')).toHaveTextContent('Estimates, not results.')
    expect(view.container.querySelector('#team-performance')).toHaveTextContent('Actual results')
    expect(screen.queryByRole('link', { name: /head.to.head/i })).toBeNull()
    expect(view.container.querySelector('a[href^="/predict"], a[href^="/players/compare"]')).toBeNull()
    expect(screen.getByRole('link', { name: 'Teams' })).toHaveAttribute('href', '/season')
    for (const link of screen.getByRole('navigation', { name: 'Team sections' }).querySelectorAll('a[href^="#"]')) {
      expect(view.container.querySelector(link.getAttribute('href')!)).not.toBeNull()
    }
    expect(view.container.querySelectorAll('[data-roster-player]').length).toBe(getRosterIndex()!.players.filter(p => p.team === 'BOS').length)
    const text = view.container.textContent!
    for (const gone of ['Last season', 'Rating history', 'Where they finish', 'Explore players', 'power rating', 'Elo']) {
      expect(text).not.toContain(gone)
    }
    expect(view.container.querySelector('#team-rating-history')).toBeNull()
    expect(view.container.querySelector('a[href^="/seasons"]')).toBeNull()
  })
  test('an unknown team is not found', async () => {
    await expect(TeamPage({ params: Promise.resolve({ abbr: 'XXX' }) })).rejects.toThrow('not found')
  })
})
