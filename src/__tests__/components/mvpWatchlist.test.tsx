import { render, screen, within } from '@testing-library/react'
import HomePage from '@/app/(app)/page'
import { MvpWatchlist } from '@/components/today/MvpWatchlist'
import { getMvpWatchlist, parseMvpWatchlist, type MvpWatchlist as List } from '@/lib/courtgeekMvpWatchlist'
import { permittedAthleteImage } from '@/lib/athleteIdentity'
import { getRosterIndex } from '@/lib/courtgeekRosterIndex'
import { readFileSync } from 'fs'
import { join } from 'path'

jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }) }))
jest.mock('@/components/live/LiveScores', () => ({ useLiveScores: () => ({}) }))

const raw = () => JSON.parse(readFileSync(join(process.cwd(), 'backend/data/courtgeek/mvp_watchlist.json'), 'utf8'))
const list = getMvpWatchlist() as List
const NOW = Date.parse('2026-11-06T12:00:00Z')
const realFetch = global.fetch
beforeEach(() => { jest.spyOn(Date, 'now').mockReturnValue(NOW); jest.useFakeTimers({ doNotFake: ['setTimeout', 'setInterval', 'nextTick', 'queueMicrotask', 'clearTimeout', 'clearInterval'] }).setSystemTime(NOW) })
afterEach(() => { global.fetch = realFetch; jest.useRealTimers(); jest.restoreAllMocks() })

describe('the committed artifact', () => {
  test('five unique contenders, with valid IDs and no image URL', () => {
    expect(list.contenders).toHaveLength(5)
    expect(new Set(list.contenders.map(c => c.athleteId)).size).toBe(5)
    for (const c of list.contenders) expect(c.athleteId).toMatch(/^\d+$/)
    expect(JSON.stringify(raw())).not.toMatch(/espncdn|headshot|nba\.com|https?:/)
  })
  test('the ranking and statistics are unchanged', () => {
    expect(list.contenders.map(c => [c.rank, c.athleteId, c.name, c.team, c.gamesPlayed, c.pts, c.reb, c.ast, c.teamWins, c.teamLosses])).toEqual([
      [1, '3945274', 'Luka Doncic', 'LAL', 8, 38.5, 8.1, 8, 7, 2],
      [2, '5104157', 'Victor Wembanyama', 'SA', 8, 29, 12.4, 3.1, 6, 2],
      [3, '4065648', 'Jayson Tatum', 'BOS', 7, 27, 6, 7.9, 6, 2],
      [4, '4871144', 'Alperen Sengun', 'HOU', 7, 22.4, 9.1, 8.1, 7, 2],
      [5, '4431678', 'Tyrese Maxey', 'PHI', 9, 28, 3.8, 5.4, 8, 1],
    ])
  })
  test('names and teams match the roster index, and every player meets the minimum', () => {
    const roster = getRosterIndex()!
    for (const c of list.contenders) {
      const row = roster.players.find(p => p.id === c.athleteId)!
      expect(row.name).toBe(c.name)
      expect(row.team).toBe(c.team)
      expect(c.gamesPlayed).toBeGreaterThanOrEqual(list.minGames)
    }
  })
})

describe('parseMvpWatchlist', () => {
  test.each([
    ['too few', (r: any) => { r.contenders.pop() }],
    ['duplicate', (r: any) => { r.contenders[1].athlete_id = r.contenders[0].athlete_id }],
    ['bad id', (r: any) => { r.contenders[0].athlete_id = 'x' }],
    ['unknown team', (r: any) => { r.contenders[0].team_abbreviation = 'XXX' }],
    ['alias team', (r: any) => { r.contenders[0].team_abbreviation = 'NYK' }],
    ['missing stat', (r: any) => { r.contenders[0].pts = null }],
    ['below minimum', (r: any) => { r.contenders[0].games_played = 1 }],
    ['broken rank', (r: any) => { r.contenders[0].rank = 3 }],
  ])('rejects %s', (_, change) => {
    const r = raw(); change(r)
    expect(parseMvpWatchlist(r)).toBeNull()
  })
  test('an image URL in the data is ignored, never carried', () => {
    const r = raw(); r.contenders[0].headshot_url = 'https://a.espncdn.com/i/headshots/nba/players/full/1.png'
    expect(JSON.stringify(parseMvpWatchlist(r))).not.toContain('espncdn')
  })
})

describe('MvpWatchlist', () => {
  test('cards link to profiles, with stats, team, rank, alt text and labels', () => {
    const view = render(<MvpWatchlist watchlist={list} />)
    expect(screen.getByRole('heading', { name: 'Top 5 MVP Contenders' })).toBeInTheDocument()
    expect(screen.getByText(/CourtGeek's current-season MVP watchlist, based on observed/)).toBeInTheDocument()
    const links = within(view.container.querySelector('ol')!).getAllByRole('link')
    expect(links).toHaveLength(5)
    list.contenders.forEach((c, i) => {
      expect(links[i]).toHaveAttribute('href', `/players/espn/${c.athleteId}`)
      expect(links[i]).toHaveTextContent(`#${c.rank} on watchlist`)
      expect(links[i]).toHaveTextContent(c.name)
      expect(links[i]).toHaveTextContent(`${c.teamName} · ${c.teamWins}–${c.teamLosses}`)
      expect(links[i]).toHaveTextContent(`${c.pts.toFixed(1)}`)
      expect(links[i]).toHaveTextContent(`${c.gamesPlayed} games played`)
      expect(links[i].querySelector('.aspect-\\[4\\/3\\]')).toHaveTextContent(c.name.split(' ').map(p => p[0]).join(''))
    })
    expect(view.container).toHaveTextContent('Not an official NBA MVP vote')
    expect(view.container).toHaveTextContent('2026–27 regular season')
    expect(view.container.textContent).not.toMatch(/\d% (chance|to win)|win probability/i)
    expect(screen.getByText('How the watchlist works').closest('details')).not.toHaveAttribute('open')
  })
  test('no athlete image renders, and permission is the only way one could', () => {
    const view = render(<MvpWatchlist watchlist={list} />)
    expect(view.container.querySelectorAll('img')).toHaveLength(0)
    for (const c of list.contenders) expect(permittedAthleteImage({ provider: 'espn', id: c.athleteId })).toBeNull()
  })
  test('an old as-of date is labelled stale, and a fresh one is not', () => {
    const fresh = render(<MvpWatchlist watchlist={{ ...list, asOf: '2026-11-05T03:30:00Z' }} />)
    expect(fresh.container).not.toHaveTextContent('Stale')
    fresh.unmount()
    const old = render(<MvpWatchlist watchlist={{ ...list, asOf: '2026-10-25T03:30:00Z' }} />)
    expect(old.container).toHaveTextContent('Stale: this list may be out of date')
    expect(old.container.querySelectorAll('[data-mvp-card]')).toHaveLength(5)
  })
  test.each([
    ['missing', null, 'unavailable right now'],
    ['another season', { ...list, season: 2026 }, 'unavailable right now'],
    ['insufficient', { ...list, status: 'insufficient_data', contenders: [] }, 'Not enough games'],
  ])('%s shows an honest state with no names', (_, value, text) => {
    const view = render(<MvpWatchlist watchlist={value as List} />)
    expect(screen.getByRole('status')).toHaveTextContent(text as string)
    expect(view.container.querySelector('[data-mvp-card]')).toBeNull()
  })
})

test('sits between Next Games and NBA Teams, and teams and games still render', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('x')) as any
  const view = render(<HomePage />)
  const [games, mvp, teams] = ['#home-games', '#home-mvp', '#home-teams'].map(s => view.container.querySelector(s)!)
  expect(games.compareDocumentPosition(mvp) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(mvp.compareDocumentPosition(teams) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(view.container.querySelectorAll('[data-team-card]')).toHaveLength(30)
  expect(global.fetch).not.toHaveBeenCalledWith(expect.stringContaining('athletes'), expect.anything())
})
