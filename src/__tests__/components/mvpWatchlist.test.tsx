import { render, screen, within } from '@testing-library/react'
import { TeamProjections } from '@/components/projections/TeamProjections'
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

const EXPERT = [
  ['5104157', 'Victor Wembanyama', 102], ['3112335', 'Nikola Jokic', 31], ['3945274', 'Luka Doncic', 28],
  ['4278073', 'Shai Gilgeous-Alexander', 26], ['3032977', 'Giannis Antetokounmpo', 8],
]
const withEmpty = (): List => ({ ...list, contenders: list.contenders.map((c, i) => i === 1 ? { ...c, gamesPlayed: 0, pts: null, reb: null, ast: null } : c) })

describe('the committed artifact', () => {
  test('exactly ESPN’s five, in order, with the expert points', () => {
    expect(list.contenders.map(c => [c.athleteId, c.name, c.expertPoints])).toEqual(EXPERT)
    expect(list.contenders.map(c => c.rank)).toEqual([1, 2, 3, 4, 5])
  })
  test('ranking source and statistics source stay distinct and dated', () => {
    expect(list.rankingSource.publishedOn).toBe('2026-08-26')
    expect(list.rankingSource.url).toContain('49643160')
    expect(list.statisticsSource).toContain('warehouse')
    expect(JSON.stringify(raw())).not.toMatch(/espncdn|headshot|"score"/)
  })
  test('names and teams match the roster index', () => {
    const roster = getRosterIndex()!
    for (const c of list.contenders) {
      const row = roster.players.find(p => p.id === c.athleteId)!
      expect(row.name).toBe(c.name)
      expect(row.team).toBe(c.team)
    }
  })
})

describe('parseMvpWatchlist', () => {
  test.each([
    ['too few', (r: any) => { r.contenders.pop() }],
    ['duplicate', (r: any) => { r.contenders[1].athlete_id = r.contenders[0].athlete_id }],
    ['bad id', (r: any) => { r.contenders[0].athlete_id = 'x' }],
    ['unknown team', (r: any) => { r.contenders[0].team_abbreviation = 'XXX' }],
    ['missing stat with games', (r: any) => { r.contenders[0].pts = null }],
    ['stats with no games', (r: any) => { r.contenders[0].games_played = 0 }],
    ['broken rank', (r: any) => { r.contenders[0].rank = 3 }],
    ['no source', (r: any) => { delete r.ranking_source }],
    ['old contract', (r: any) => { r.schema_version = 1 }],
  ])('rejects %s', (_, change) => {
    const r = raw(); change(r)
    expect(parseMvpWatchlist(r)).toBeNull()
  })
  test('no qualifying games and no team are accepted, as nulls', () => {
    const r = raw()
    Object.assign(r.contenders[0], { games_played: 0, pts: null, reb: null, ast: null, team_abbreviation: null, team_espn_id: null, team_wins: null, team_losses: null })
    expect(parseMvpWatchlist(r)!.contenders[0]).toMatchObject({ pts: null, team: null, gamesPlayed: 0 })
  })
  test('an image URL in the data is ignored, never carried', () => {
    const r = raw(); r.contenders[0].headshot_url = 'https://a.espncdn.com/i/headshots/nba/players/full/1.png'
    expect(JSON.stringify(parseMvpWatchlist(r))).not.toContain('espncdn')
  })
})

describe('MvpWatchlist', () => {
  test('cards link to profiles, with stats, team, rank, points and labels', () => {
    const view = render(<MvpWatchlist watchlist={list} />)
    expect(screen.getByRole('heading', { name: 'Top 5 MVP Contenders' })).toBeInTheDocument()
    expect(view.container).toHaveTextContent("Order: ESPN preseason expert forecast, August 26, 2026 · stats from 2026–27 games")
    const links = within(view.container.querySelector('ol')!).getAllByRole('link')
    expect(links).toHaveLength(5)
    list.contenders.forEach((c, i) => {
      expect(links[i]).toHaveAttribute('href', `/players/espn/${c.athleteId}`)
      expect(links[i]).toHaveTextContent(`#${c.rank} in ESPN forecast`)
      expect(links[i]).toHaveTextContent(`${c.expertPoints} ESPN expert panel points`)
      expect(links[i]).toHaveTextContent(c.name)
      expect(links[i]).toHaveTextContent(`${c.teamName} · ${c.teamWins}–${c.teamLosses}`)
      expect(links[i]).toHaveTextContent(c.pts!.toFixed(1))
      expect(links[i]).toHaveTextContent(`${c.gamesPlayed} games played`)
    })
    expect(view.container).toHaveTextContent('not official voting')
    expect(view.container.textContent).not.toMatch(/watchlist score|win percentage|multiplied|\d% (chance|to win)/i)
    expect(screen.getByRole('link', { name: 'ESPN expert forecast' })).toHaveAttribute('href', list.rankingSource.url)
    expect(screen.getByText('How the watchlist works').closest('details')).not.toHaveAttribute('open')
  })
  test('a candidate without qualifying games stays, with no invented zeros', () => {
    const view = render(<MvpWatchlist watchlist={withEmpty()} />)
    const card = view.container.querySelector(`[data-mvp-card="${list.contenders[1].athleteId}"]`)!
    expect(view.container.querySelectorAll('[data-mvp-card]')).toHaveLength(5)
    expect(card).toHaveTextContent('No qualifying 2026–27 games yet')
    expect(card).not.toHaveTextContent('0.0')
  })
  test('each MVP card renders its matching public ESPN headshot', () => {
    const view = render(<MvpWatchlist watchlist={list} />)
    expect(view.container.querySelectorAll('img')).toHaveLength(list.contenders.length)
    for (const c of list.contenders) {
      expect(view.container.querySelector(`[data-mvp-card="${c.athleteId}"] img`)).toHaveAttribute('src', `https://a.espncdn.com/i/headshots/nba/players/full/${c.athleteId}.png`)
      expect(permittedAthleteImage({ provider: 'espn', id: c.athleteId }, 'mvp-watchlist')).toBeNull()
    }
  })
  test('an old as-of date is labelled stale, and a fresh one is not', () => {
    const fresh = render(<MvpWatchlist watchlist={{ ...list, asOf: '2026-11-05T03:30:00Z' }} />)
    expect(fresh.container).not.toHaveTextContent('Stale')
    fresh.unmount()
    const old = render(<MvpWatchlist watchlist={{ ...list, asOf: '2026-10-25T03:30:00Z' }} />)
    expect(old.container).toHaveTextContent('Stale')
    expect(old.container.querySelectorAll('[data-mvp-card]')).toHaveLength(5)
  })
  test.each([
    ['missing', null],
    ['another season', { ...list, season: 2026 }],
  ])('%s shows an honest state with no names', (_, value) => {
    const view = render(<MvpWatchlist watchlist={value as List | null} />)
    expect(screen.getByRole('status')).toHaveTextContent('unavailable right now')
    expect(view.container.querySelector('[data-mvp-card]')).toBeNull()
  })
})

test('leads the Projections page, before the other awards, with no standings tables', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('x')) as any
  const view = render(<TeamProjections />)
  const [mvp, awards] = ['#home-mvp', '#awards-title'].map(s => view.container.querySelector(s)!)
  expect(mvp.compareDocumentPosition(awards) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  // Standings live on /season only.
  expect(view.container).not.toHaveTextContent('Proj. W-L')
  expect(global.fetch).not.toHaveBeenCalledWith(expect.stringContaining('athletes'), expect.anything())
})
