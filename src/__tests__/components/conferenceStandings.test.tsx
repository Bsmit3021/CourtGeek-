import { render, screen, within } from '@testing-library/react'

import { ConferenceStandings } from '@/components/standings/ConferenceStandings'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import type { StandingsSnapshot, StandingsView, TeamStanding } from '@/lib/standings'

const mockUseStandings = jest.fn()
jest.mock('@/hooks/useStandings', () => ({ useStandings: () => mockUseStandings() }))

const EAST = new Set(['ATL','BKN','BOS','CHA','CHI','CLE','DET','IND','MIA','MIL','NY','ORL','PHI','TOR','WSH'])

function team(abbreviation: string, seed: number, over: Partial<TeamStanding> = {}): TeamStanding {
  const known = MATCHUP_OPPONENTS.find(t => t.abbreviation === abbreviation)!
  const wins = 20 - seed
  return {
    espnTeamId: known.espnId, abbreviation, name: known.name,
    conference: EAST.has(abbreviation) ? 'East' : 'West',
    wins, losses: seed, winPct: wins / (wins + seed), conferenceRank: seed,
    gamesBehind: seed === 1 ? 0 : seed - 1, streak: seed % 2 ? seed : -seed,
    lastTen: { wins: 10 - Math.min(seed, 10), losses: Math.min(seed, 10) },
    logo: null, ...over,
  }
}

const snapshot = (over: Partial<TeamStanding>[] = []): StandingsSnapshot => {
  const abbrs = MATCHUP_OPPONENTS.map(t => t.abbreviation)
  const east = abbrs.filter(a => EAST.has(a))
  const west = abbrs.filter(a => !EAST.has(a))
  const teams = [...east, ...west].map((a, i) => team(a, (i % 15) + 1, over[i] ?? {}))
  return {
    status: 'ok', season: 2027, seasonLabel: '2026-27',
    providerTimestamp: '2026-11-27T23:00:00.000Z', fetchedAt: '2026-11-27T23:00:00.000Z', teams,
  }
}

const view = (over: Partial<StandingsView & { loading: boolean; failed: boolean; retry: () => void }> = {}) =>
  mockUseStandings.mockReturnValue({ freshness: 'current', snapshot: snapshot(), loading: false, failed: false, retry: jest.fn(), ...over })

beforeEach(() => mockUseStandings.mockReset())

describe('conference standings', () => {
  test('both conferences render, fifteen teams each, in provider seed order', () => {
    view()
    render(<ConferenceStandings />)
    for (const [label, first] of [['Eastern Conference', 'Atlanta Hawks'], ['Western Conference', 'Dallas Mavericks']] as const) {
      const table = within(screen.getByRole('table', { name: new RegExp(label) }))
      expect(table.getAllByRole('row')).toHaveLength(16) // 15 teams + the header
      expect(table.getAllByRole('row')[1]).toHaveTextContent(first)
    }
  })

  test('every column the page promises is present', () => {
    view()
    render(<ConferenceStandings />)
    const header = within(screen.getAllByRole('table')[0]).getAllByRole('row')[0]
    expect(within(header).getAllByRole('columnheader').map(c => c.textContent))
      .toEqual(['#', 'Team', 'W', 'L', 'PCT', 'GB', 'L10', 'STRK'])
  })

  test('win percentage is the three-decimal form, and the leader is not "0" games behind', () => {
    view()
    render(<ConferenceStandings />)
    const leader = within(screen.getAllByRole('table')[0]).getAllByRole('row')[1]
    const cells = within(leader).getAllByRole('cell').map(c => c.textContent)
    expect(cells[4]).toBe('.950')   // 19–1
    expect(cells[5]).toBe('—')      // games behind itself is a dash, never 0
  })

  test('a missing streak reads as a dash, not as zero', () => {
    const base = snapshot()
    base.teams[0] = { ...base.teams[0], streak: null, lastTen: null, gamesBehind: null }
    view({ snapshot: base })
    render(<ConferenceStandings />)
    const row = within(screen.getAllByRole('table')[0]).getAllByRole('row')[1]
    const cells = within(row).getAllByRole('cell').map(c => c.textContent)
    expect([cells[5], cells[6], cells[7]]).toEqual(['—', '—', '—'])
  })

  test('a streak is signed in the provider’s own notation', () => {
    const base = snapshot()
    base.teams[0] = { ...base.teams[0], streak: 4 }
    base.teams[1] = { ...base.teams[1], streak: -3 }
    view({ snapshot: base })
    render(<ConferenceStandings />)
    const rows = within(screen.getAllByRole('table')[0]).getAllByRole('row')
    expect(within(rows[1]).getAllByRole('cell').at(-1)).toHaveTextContent('W4')
    expect(within(rows[2]).getAllByRole('cell').at(-1)).toHaveTextContent('L3')
  })

  test('unverified seeds blank the rank column and say so', () => {
    const base = snapshot()
    base.teams = base.teams.map(t => ({ ...t, conferenceRank: null }))
    view({ snapshot: base })
    render(<ConferenceStandings />)
    const row = within(screen.getAllByRole('table')[0]).getAllByRole('row')[1]
    expect(within(row).getAllByRole('cell')[0]).toHaveTextContent('—')
    expect(screen.getByRole('status')).toHaveTextContent(/not a verified seeding/)
  })

  test('nothing on the page is presented as a projection', () => {
    view()
    const { container } = render(<ConferenceStandings />)
    expect(screen.getByRole('status')).toHaveTextContent(/Nothing on this page is a projection/)
    // The page may SAY "not a forecast" — what it must never do is carry one.
    // These are the things that would make an observed table read as a model
    // output: a projected finish, odds, or the forecast's own scoring panel.
    expect(container.textContent).not.toMatch(/projected|win probability|playoff odds|expected record|Brier|Evidence/i)
  })

  test('a stale snapshot says so without hiding the table', () => {
    view({ freshness: 'stale' })
    render(<ConferenceStandings />)
    expect(screen.getAllByRole('table')).toHaveLength(2)
    expect(screen.getByRole('status')).toHaveTextContent(/Stale/)
  })

  test('loading and unavailable are different states, and neither invents a table', () => {
    view({ snapshot: null, loading: true })
    const { unmount } = render(<ConferenceStandings />)
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent(/Loading current-season standings/)
    unmount()

    view({ snapshot: null, loading: false, freshness: 'unavailable' })
    render(<ConferenceStandings />)
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent(/Standings are unavailable/)
  })

  test('half a conference is not shown as a conference', () => {
    const base = snapshot()
    base.teams = base.teams.filter(t => t.conference === 'East')
    view({ snapshot: base })
    render(<ConferenceStandings />)
    expect(screen.queryByRole('table')).toBeNull()
  })
})
