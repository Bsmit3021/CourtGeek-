import { render, screen } from '@testing-library/react'
import { SlateRollover } from '@/components/today/SlateRollover'
import { TrendingProps } from '@/components/today/TrendingProps'
import { KeyPlayers } from '@/components/forecast/KeyPlayers'
import { selectPlayerOdds } from '@/lib/courtgeekPlayerProps'
import { selectSlateIndex } from '@/lib/slate'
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
    // Daylight saving: 04:30 UTC Nov 1 is 00:30 EDT Nov 1 (DST ends 06:00 UTC).
    expect(selectSlateIndex([['2026-10-31', []], ['2026-11-01', []]], new Date('2026-11-01T04:30:00Z'))).toBe(1)
    expect(selectSlateIndex(days, new Date('2026-12-01T12:00:00Z'))).toBe(-1)
  })
  test('a build whose slate the reader has passed says so and links the reader\'s day', () => {
    fakeClock('2026-11-08T15:00:00Z')
    render(<SlateRollover day="2026-11-07" />)
    expect(screen.getByRole('status')).toHaveTextContent("Not today's slate.")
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
