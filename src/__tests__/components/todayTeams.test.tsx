import { render, screen, waitFor } from '@testing-library/react'
import { TodayTeams, type TodayTeam } from '@/components/today/TodayTeams'

const teams: TodayTeam[] = [
  { abbreviation: 'BOS', name: 'Boston Celtics', conference: 'East', pPlayoffs: 0.81, pTitle: 0.123 },
  { abbreviation: 'PHI', name: 'Philadelphia 76ers', conference: 'East', pPlayoffs: 0.7, pTitle: null },
  { abbreviation: 'POR', name: 'Portland Trail Blazers', conference: 'West', pPlayoffs: null, pTitle: 0.01 },
]
const row = (abbreviation: string, wins: number, losses: number, conferenceRank: number | null) => ({ abbreviation, wins, losses, conferenceRank })
const answer = (at: string, season = 2027) => ({ ok: true, json: async () => ({
  status: 'ok', season, seasonLabel: '2026-27', fetchedAt: at, providerTimestamp: at,
  teams: [row('PHI', 8, 1, 1), row('BOS', 6, 2, 3), row('POR', 0, 0, null)],
}) })
const NOW = Date.parse('2026-11-06T02:00:00Z')
const card = (view: ReturnType<typeof render>, abbreviation: string) => view.container.querySelector(`[data-team-card="${abbreviation}"]`)!
const realFetch = global.fetch
beforeEach(() => { jest.spyOn(Date, 'now').mockReturnValue(NOW) })
afterEach(() => { global.fetch = realFetch; jest.restoreAllMocks() })

test('shows actual records and provider ranks, in provider order, with a real 0–0', async () => {
  global.fetch = jest.fn().mockResolvedValue(answer(new Date(NOW).toISOString())) as any
  const view = render(<TodayTeams teams={teams} />)
  await waitFor(() => expect(card(view, 'BOS')).toHaveTextContent('6–2 · #3 East'))
  expect(card(view, 'PHI')).toHaveTextContent('8–1 · #1 East')
  expect(card(view, 'POR')).toHaveTextContent('0–0 · Rank unverified')
  const order = [...view.container.querySelectorAll('[data-team-card]')].map(c => c.getAttribute('data-team-card'))
  expect(order).toEqual(['PHI', 'BOS', 'POR'])
  const status = screen.getByRole('status')
  expect(status).toHaveTextContent('Current-season standings: observed 2026-27 W–L records')
  expect(status).toHaveTextContent(/last retrieved Nov \d+, \d+:\d\d [AP]M/)
  // The 'rechecked about every five minutes' note now lives on How It Works.
  expect(status).not.toHaveTextContent('not instantly')
  expect(status).not.toHaveTextContent('Stale')
  expect(status.textContent).not.toMatch(/\blive\b/i)
})
test('stale records stay visible and are labelled', async () => {
  global.fetch = jest.fn().mockResolvedValue(answer(new Date(NOW - 3_600_000).toISOString())) as any
  const view = render(<TodayTeams teams={teams} />)
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Stale'))
  expect(card(view, 'BOS')).toHaveTextContent('6–2')
})
test.each([
  ['provider failure', () => jest.fn().mockRejectedValue(new Error('offline'))],
  ['last season', () => jest.fn().mockResolvedValue(answer(new Date(NOW).toISOString(), 2026))],
  ['build placeholder', () => jest.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'unavailable', reason: 'provider_failure' }) })],
])('%s keeps cards and projections, W–L unavailable, no zeros', async (_, make) => {
  global.fetch = make() as any
  const view = render(<TodayTeams teams={teams} />)
  await waitFor(() => expect(card(view, 'BOS')).toHaveTextContent('W–L unavailable'))
  expect(screen.getByRole('status')).toHaveTextContent('No earlier season')
  expect(card(view, 'BOS')).not.toHaveTextContent('0–0')
  expect(card(view, 'BOS')).toHaveTextContent('81%')
  expect(card(view, 'BOS')).toHaveTextContent('12.3%')
})
test('a missing projection says unavailable', async () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<TodayTeams teams={teams} />)
  await waitFor(() => expect(card(view, 'PHI')).toHaveTextContent('Title Unavailable'))
  expect(card(view, 'POR')).toHaveTextContent('Playoffs Unavailable')
})
