import { act, render, screen } from '@testing-library/react'
import { SlateRollover } from '@/components/today/SlateRollover'
import { TrendingProps } from '@/components/today/TrendingProps'
import { KeyPlayers } from '@/components/forecast/KeyPlayers'
import { selectPlayerOdds } from '@/lib/courtgeekPlayerProps'
import { nbaDay, selectSlateIndex } from '@/lib/slate'
import { defaultSlateDay } from '@/components/schedule/DailySlate'
import { selectTrendingProps } from '@/lib/trendingProps'

const days = [['2026-11-06', []], ['2026-11-07', []], ['2026-11-08', []]] as const
const fakeClock = (iso: string) => {
  jest.useFakeTimers({ doNotFake: ['setTimeout', 'setInterval', 'clearTimeout', 'clearInterval', 'nextTick', 'setImmediate', 'queueMicrotask'] })
  jest.setSystemTime(new Date(iso))
}
afterEach(() => jest.useRealTimers())

describe('Eastern-date slate rollover', () => {
  test('the slate is the Eastern calendar day, not UTC and not the oldest day in the file', () => {
    // 03:30 UTC Nov 7 is still Nov 6 in New York.
    expect(selectSlateIndex(days, new Date('2026-11-07T03:30:00Z'))).toBe(0)
    // The 04:30 ET daily build on Nov 7.
    expect(selectSlateIndex(days, new Date('2026-11-07T09:30:00Z'))).toBe(1)
    // No game on the day itself: the next published day.
    expect(selectSlateIndex([['2026-11-06', []], ['2026-11-09', []]], new Date('2026-11-07T15:00:00Z'))).toBe(1)
    // Daylight saving: 04:30 UTC Nov 1 is 00:30 EDT, before the 1:00 AM switch, so still Oct 31's slate.
    expect(selectSlateIndex([['2026-10-31', []], ['2026-11-01', []]], new Date('2026-11-01T04:30:00Z'))).toBe(0)
    expect(selectSlateIndex([['2026-10-31', []], ['2026-11-01', []]], new Date('2026-11-01T05:00:00Z'))).toBe(1)
    expect(selectSlateIndex(days, new Date('2026-12-01T12:00:00Z'))).toBe(-1)
  })
  test('a build whose slate the reader has passed says so and links the reader\'s day', () => {
    fakeClock('2026-11-08T15:00:00Z')
    render(<SlateRollover day="2026-11-07"><p>Old players</p></SlateRollover>)
    expect(screen.getByRole('status')).toHaveTextContent("Today's slate isn't published yet")
    expect(screen.queryByText('Old players')).toBeNull()
    expect(screen.getByText('Sunday, November 8')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: "Open today's games →" })).toHaveAttribute('href', '/games?date=2026-11-08')
  })
  test('on the slate day itself nothing is shown', () => {
    fakeClock('2026-11-08T03:00:00Z') // 22:00 ET Nov 7
    const view = render(<SlateRollover day="2026-11-07" />)
    expect(view.container).toBeEmptyDOMElement()
  })
})

// Labelled fixture: these odds are synthetic and never published.
const FIXTURE_PROPS = {
  schema_version: 1, generated_at: '2026-11-07T09:35:00Z', status: 'ok', slate_date: '2026-11-07',
  games: [{ game_id: 'fx1', commence_time: '2026-11-08T00:40:00Z', home: 'ATL', away: 'BKN' },
          { game_id: 'fx-old', commence_time: '2026-11-06T00:10:00Z', home: 'ATL', away: 'BKN' }],
  players: { '1': [{ game_id: 'fx1', market: 'player_points', bookmaker: 'Fixture Book', line: 20.5, over: -110, under: -110, last_update: '2026-11-07T09:30:00Z' },
                   { game_id: 'fx1', market: 'player_points', bookmaker: 'Fixture Book 2', line: 20.5, over: -115, under: -105, last_update: '2026-11-07T09:30:00Z' }] },
}
const roster = { season: 2027, retrievedAt: '2026-11-06T00:00:00Z', players: [{ id: '1', name: 'Fixture Player', team: 'ATL', position: 'G' }] }
const history = { players: { 'espn:1': { observations: Array.from({ length: 10 }, (_, i) => ({ pts: 15 + i * 2, reb: 4, ast: 3, date_utc: `2026-10-${10 + i}T00:00:00Z` })) } } } as never

describe('odds snapshots against the displayed slate', () => {
  test('a populated sidebar renders entries from a matching snapshot', () => {
    fakeClock('2026-11-07T10:00:00Z')
    const data = selectTrendingProps([{ game_id: 'fx1', home: { abbreviation: 'ATL' }, away: { abbreviation: 'BKN' } }], roster, history, FIXTURE_PROPS, new Date())
    const view = render(<TrendingProps data={data} />)
    expect(view.container.querySelectorAll('[data-trending-entry]')).toHaveLength(1)
    expect(view.container.querySelector('[data-trending-hit]')).toHaveTextContent('L10 7/10 over')
    expect(view.container.querySelector('[data-trending-stamp]')).not.toHaveTextContent('Stale')
  })
  test('a snapshot for another slate gives nothing, never another day\'s lines', () => {
    const data = selectTrendingProps([{ game_id: 'fx-other', home: { abbreviation: 'ATL' }, away: { abbreviation: 'BKN' } }], roster, history, FIXTURE_PROPS, new Date('2026-11-07T10:00:00Z'))
    expect(data).toEqual({ entries: [], oddsGeneratedAt: null })
  })
  test('a missing snapshot and a quota-stopped snapshot are reported, not blank', () => {
    expect(selectPlayerOdds(null, '1', new Date('2026-11-07T10:00:00Z'))).toMatchObject({ reason: 'not_published' })
    expect(selectPlayerOdds({ ...FIXTURE_PROPS, status: 'quota_exhausted', players: {} }, '1', new Date('2026-11-07T10:00:00Z'))).toMatchObject({ reason: 'quota_exhausted' })
  })
  test('the morning snapshot reads stale by evening on Key Players', () => {
    fakeClock('2026-11-07T23:00:00Z')
    render(<KeyPlayers gameId="fx1" awayName="Brooklyn Nets" homeName="Atlanta Hawks" data={{ oddsGeneratedAt: FIXTURE_PROPS.generated_at, away: null,
      home: { athleteId: '1', name: 'Fixture Player', team: 'ATL', category: 'PTS', line: 20.5, books: 2, l5Average: 30, l5Sample: 5, l5Hit: { over: 5, under: 0, push: 0, sample: 5, missing: 0, rate: 1 } } }} />)
    expect(document.querySelector('[data-key-player="1"] [data-line]')).toHaveTextContent('stale')
  })
})

describe('the 1:00 AM ET slate switch', () => {
  test.each([
    ['2026-11-12T05:59:00Z', '2026-11-11'], // 00:59 EST: last night's slate
    ['2026-11-12T06:00:00Z', '2026-11-12'], // 01:00 EST: the new day
    ['2027-03-14T05:59:00Z', '2027-03-13'], // spring forward, 00:59 EST
    ['2027-03-14T06:00:00Z', '2027-03-14'], // 01:00 EST
    ['2027-03-14T07:00:00Z', '2027-03-14'], // 03:00 EDT (02:00 never happens)
    ['2026-11-01T04:59:00Z', '2026-10-31'], // fall back, 00:59 EDT
    ['2026-11-01T05:00:00Z', '2026-11-01'], // first 01:00 EDT
    ['2026-11-01T06:30:00Z', '2026-11-01'], // repeated 01:30 EST stays on the new day
    ['2027-04-12T04:59:00Z', '2027-04-11'], // summer, 00:59 EDT
    ['2027-04-12T05:00:00Z', '2027-04-12'], // 01:00 EDT
  ])('%s is NBA day %s', (iso, day) => {
    expect(nbaDay(new Date(iso))).toBe(day)
  })

  test('the build picks the new slate from 1 AM, and a game-free day shows the next game day', () => {
    const file = [['2026-11-11', []], ['2026-11-13', []]] as const
    expect(selectSlateIndex(file, new Date('2026-11-12T05:30:00Z'))).toBe(0) // 00:30 EST: Nov 11 still current
    expect(selectSlateIndex(file, new Date('2026-11-12T06:00:00Z'))).toBe(1) // 01:00 EST: Nov 12 has none, Nov 13 shown
  })

  test('Games opens on the reader\'s NBA day even from HTML built the evening before (delayed refresh)', () => {
    const games = [{ date_utc: '2026-11-12T00:30:00Z' }, { date_utc: '2026-11-13T00:30:00Z' }] // Nov 11 and Nov 12 ET
    // Built for Nov 11; the 1 AM rebuild has not happened yet.
    expect(defaultSlateDay(games, new Date('2026-11-12T05:30:00Z'), '2026-11-11')).toBe('2026-11-11')
    expect(defaultSlateDay(games, new Date('2026-11-12T06:10:00Z'), '2026-11-11')).toBe('2026-11-12')
    // Nothing published that late: keep the build's day rather than a blank slate.
    expect(defaultSlateDay(games, new Date('2026-12-01T12:00:00Z'), '2026-11-12')).toBe('2026-11-12')
  })

  test('Today flags a page still showing last night after 1 AM, and not before', () => {
    fakeClock('2026-11-12T06:30:00Z') // 01:30 EST
    render(<SlateRollover day="2026-11-11" />)
    expect(screen.getByRole('link', { name: "Open today's games →" })).toHaveAttribute('href', '/games?date=2026-11-12')
  })

  test('a page opened before 1 AM withdraws last night\'s players when the clock passes 1 AM', () => {
    jest.useFakeTimers() // timers too: the page's own minute clock must fire
    jest.setSystemTime(new Date('2026-11-12T05:50:00Z')) // 00:50 EST
    render(<SlateRollover day="2026-11-11" search={<p>Search</p>}><p>Wed players and lines</p></SlateRollover>)
    expect(screen.getByText('Wed players and lines')).toBeInTheDocument()
    act(() => { jest.advanceTimersByTime(11 * 60_000) }) // 01:01 EST, tab left open
    expect(screen.queryByText('Wed players and lines')).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent("Today's slate isn't published yet")
    expect(screen.getByText('Thursday, November 12')).toBeInTheDocument()
    expect(screen.getByText('Search')).toBeInTheDocument()
  })

  test('at exactly 1:00:00 AM ET an open page switches to the bundled next day, with no rebuild', () => {
    jest.useFakeTimers()
    jest.setSystemTime(new Date('2026-11-12T05:59:30Z')) // 00:59:30 EST
    render(<SlateRollover day="2026-11-11" next={{ day: '2026-11-12', view: <p>Thu players</p> }}><p>Wed players and lines</p></SlateRollover>)
    expect(screen.getByText('Wed players and lines')).toBeInTheDocument()
    act(() => { jest.advanceTimersByTime(29_000) }) // 00:59:59
    expect(screen.getByText('Wed players and lines')).toBeInTheDocument()
    act(() => { jest.advanceTimersByTime(1_100) }) // 01:00:00.1
    expect(screen.queryByText('Wed players and lines')).toBeNull()
    expect(screen.getByText('Thu players')).toBeInTheDocument()
  })

  test('a no-game day shows the next bundled game day, as the build-time rule does', () => {
    fakeClock('2026-11-12T15:00:00Z') // Nov 12, no games; next slate Nov 13
    render(<SlateRollover day="2026-11-11" next={{ day: '2026-11-13', view: <p>Fri players</p> }}><p>Wed</p></SlateRollover>)
    expect(screen.getByText('Fri players')).toBeInTheDocument()
  })

  test('past every bundled day (publication delayed), neither old slate is shown', () => {
    fakeClock('2026-11-13T15:00:00Z')
    render(<SlateRollover day="2026-11-11" next={{ day: '2026-11-12', view: <p>Thu players</p> }}><p>Wed</p></SlateRollover>)
    expect(screen.queryByText('Thu players')).toBeNull()
    expect(screen.queryByText('Wed')).toBeNull()
    expect(screen.getByRole('status')).toHaveTextContent("Today's slate isn't published yet")
  })

  test('a machine that slept across 1 AM rolls over on wake', () => {
    fakeClock('2026-11-12T05:50:00Z')
    render(<SlateRollover day="2026-11-11"><p>Wed players and lines</p></SlateRollover>)
    jest.setSystemTime(new Date('2026-11-12T09:00:00Z'))
    act(() => { window.dispatchEvent(new Event('focus')) })
    expect(screen.queryByText('Wed players and lines')).toBeNull()
  })

  test('between midnight and 1 AM last night\'s slate is still current', () => {
    fakeClock('2026-11-12T05:30:00Z') // 00:30 EST
    const view = render(<SlateRollover day="2026-11-11" />)
    expect(view.container).toBeEmptyDOMElement()
  })
})
