import { act, render, screen, within } from '@testing-library/react'

import { GameCard } from '@/components/forecast/GameCard'
import { LiveBadge } from '@/components/live/LiveBadge'
import { LiveGame } from '@/components/game/LiveGame'
import { LiveSlate } from '@/components/live/LiveSlate'
import type { GameForecast } from '@/lib/artifacts'
import type { LiveScore } from '@/lib/espnLive'

const forecast = (id: string, dateUtc: string): GameForecast => ({
  game_id: id,
  date_utc: dateUtc,
  venue: 'TD Garden',
  neutral_site: false,
  home: {
    team_id: 2, name: 'Boston Celtics', abbreviation: 'BOS',
    conference: 'Eastern Conference', logo: null, elo: 1582,
  },
  away: {
    team_id: 8, name: 'Detroit Pistons', abbreviation: 'DET',
    conference: 'Eastern Conference', logo: null, elo: 1588,
  },
  p_home: 0.571,
  p_away: 0.429,
  exp_margin: 2.8,
  exp_total: 217.4,
  exp_home_score: 110.1,
  exp_away_score: 107.3,
  margin_sd: 13.1,
  total_sd: 20.4,
})

const liveRow = (over: Partial<LiveScore> = {}): LiveScore => ({
  id: '1',
  state: 'in',
  completed: false,
  period: 3,
  displayClock: '4:12',
  homeScore: 87,
  awayScore: 90,
  startUtc: '2026-10-20T23:00Z',
  ...over,
})

/** Scoreboard-shaped event, matching the recorded envelope. */
const inEvent = (id: string, awayScore: string, homeScore: string) => ({
  id,
  date: '2026-10-20T23:00Z',
  competitions: [
    {
      competitors: [
        { id: 'h', homeAway: 'home', score: homeScore },
        { id: 'a', homeAway: 'away', score: awayScore },
      ],
    },
  ],
  status: {
    displayClock: '4:12',
    period: 3,
    type: { id: '2', name: 'STATUS_IN_PROGRESS', state: 'in', completed: false },
  },
})

const jsonResponse = (payload: unknown) =>
  ({ ok: true, json: async () => payload }) as Response

describe('LiveBadge', () => {
  it('carries the word, never the dot alone', () => {
    // Colour-only state is forbidden here for the same reason a
    // probability is never a bar without a number.
    render(<LiveBadge />)
    expect(screen.getByText('Live')).toBeInTheDocument()
  })
})

describe('GameCard with a live row', () => {
  it('overlays score, period, clock and the badge on an in-progress game', () => {
    render(<GameCard game={forecast('1', '2026-10-20T23:00:00+00:00')} live={liveRow()} />)
    const score = screen.getByText('90–87')
    expect(score).toHaveAttribute('data-score', 'live')
    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(screen.getByText('Q3 · 4:12')).toBeInTheDocument()
  })

  it('keeps the pre-game forecast visible beside the live score', () => {
    // The whole point of the overlay is watching the forecast meet
    // reality — the probability may never disappear behind the score.
    render(<GameCard game={forecast('1', '2026-10-20T23:00:00+00:00')} live={liveRow()} />)
    expect(screen.getByText('57.1%')).toBeInTheDocument()
    expect(screen.getByText('42.9%')).toBeInTheDocument()
    expect(screen.getByText(/made before tip-off/i)).toBeInTheDocument()
  })

  it('shows FINAL with the final score once completed', () => {
    render(
      <GameCard
        game={forecast('1', '2026-10-20T23:00:00+00:00')}
        live={liveRow({ state: 'post', completed: true, homeScore: 112, awayScore: 104 })}
      />,
    )
    expect(screen.getByText('Final')).toBeInTheDocument()
    expect(screen.getByText('104–112')).toHaveAttribute('data-score', 'final')
    expect(screen.queryByText('Live')).not.toBeInTheDocument()
  })

  it('treats a post-but-not-completed row as a postponement, not a final', () => {
    // ESPN keeps a postponed event forever with completed: false and files
    // the makeup under a NEW id — rendering this as FINAL 0–0 would be a
    // fabricated result.
    render(
      <GameCard
        game={forecast('1', '2026-10-20T23:00:00+00:00')}
        live={liveRow({ state: 'post', completed: false, homeScore: 0, awayScore: 0 })}
      />,
    )
    expect(screen.queryByText('Final')).not.toBeInTheDocument()
    expect(screen.getByText('vs')).toHaveAttribute('data-score', 'pending')
  })

  it('falls back to vs when a live row carries no scores', () => {
    render(
      <GameCard
        game={forecast('1', '2026-10-20T23:00:00+00:00')}
        live={liveRow({ homeScore: null, awayScore: null })}
      />,
    )
    expect(screen.getByText('vs')).toHaveAttribute('data-score', 'pending')
  })
})

describe('LiveSlate', () => {
  beforeEach(() => {
    jest.useFakeTimers()
    global.fetch = jest.fn()
  })
  afterEach(() => {
    jest.useRealTimers()
    jest.restoreAllMocks()
  })

  it('overlays only ids the slate already renders', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:30:00Z'))
    // The board carries our game AND a game the forecasts never listed —
    // the second must produce nothing, anywhere.
    ;(global.fetch as jest.Mock).mockResolvedValue(
      jsonResponse({
        events: [inEvent('401800001', '90', '87'), inEvent('999999', '118', '120')],
      }),
    )

    const { unmount } = render(
      <LiveSlate
        games={[
          forecast('401800001', '2026-10-20T23:00:00+00:00'),
          forecast('55555', '2026-10-21T00:00:00+00:00'),
        ]}
      />,
    )
    await act(async () => {})

    expect(screen.getByText('90–87')).toBeInTheDocument()
    expect(screen.queryByText('118–120')).not.toBeInTheDocument()
    expect(screen.queryByText('120–118')).not.toBeInTheDocument()
    // The card without a live row still reads as an upcoming fixture.
    expect(screen.getByText('vs')).toHaveAttribute('data-score', 'pending')
    unmount()
  })

  it('polls at 30s while a game is in progress', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:30:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(
      jsonResponse({ events: [inEvent('401800001', '90', '87')] }),
    )

    const { unmount } = render(
      <LiveSlate games={[forecast('401800001', '2026-10-20T23:00:00+00:00')]} />,
    )
    await act(async () => {})
    expect(global.fetch).toHaveBeenCalledTimes(1)

    await act(async () => {
      await jest.advanceTimersByTimeAsync(30_000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)
    unmount()
  })

  it('fetches once and goes quiet when nothing is live — the offseason', async () => {
    jest.setSystemTime(new Date('2026-08-25T12:00:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(jsonResponse({ events: [] }))

    const { unmount } = render(
      <LiveSlate games={[forecast('401800001', '2026-10-20T23:00:00+00:00')]} />,
    )
    await act(async () => {})
    expect(global.fetch).toHaveBeenCalledTimes(1)

    await act(async () => {
      await jest.advanceTimersByTimeAsync(6 * 3_600_000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(1)
    unmount()
  })

  it('pauses while the tab is hidden and refreshes the moment it returns', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:30:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(
      jsonResponse({ events: [inEvent('401800001', '90', '87')] }),
    )
    const visibility = jest.spyOn(document, 'visibilityState', 'get')
    visibility.mockReturnValue('visible')

    const { unmount } = render(
      <LiveSlate games={[forecast('401800001', '2026-10-20T23:00:00+00:00')]} />,
    )
    await act(async () => {})
    expect(global.fetch).toHaveBeenCalledTimes(1)

    visibility.mockReturnValue('hidden')
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await act(async () => {
      await jest.advanceTimersByTimeAsync(5 * 60_000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(1)

    // Coming back polls at once rather than up to a full interval stale.
    visibility.mockReturnValue('visible')
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(global.fetch).toHaveBeenCalledTimes(2)
    unmount()
  })

  it('shows nothing live when the fetch fails — absent renders as absent', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:30:00Z'))
    ;(global.fetch as jest.Mock).mockRejectedValue(new Error('offline'))

    const { unmount } = render(
      <LiveSlate games={[forecast('401800001', '2026-10-20T23:00:00+00:00')]} />,
    )
    await act(async () => {})
    expect(screen.getByText('vs')).toHaveAttribute('data-score', 'pending')
    expect(screen.queryByText('Live')).not.toBeInTheDocument()
    unmount()
  })
})

describe('LiveGame on a game page', () => {
  beforeEach(() => {
    jest.useFakeTimers()
    global.fetch = jest.fn()
  })
  afterEach(() => {
    jest.useRealTimers()
    jest.restoreAllMocks()
  })

  const strip = (dateUtc: string) => (
    <LiveGame gameId="401800001" dateUtc={dateUtc} home={{ abbreviation: 'BOS', name: 'Boston Celtics', href: '/teams/BOS' }}
      away={{ abbreviation: 'DET', name: 'Detroit Pistons', href: '/teams/DET' }} />
  )
  const board = () => document.querySelector('[data-scoreboard]')!
  const scores = () => Array.from(document.querySelectorAll('[data-score]')).map((c) => c.getAttribute('data-score'))

  it('makes no request at all months before tip', async () => {
    jest.setSystemTime(new Date('2026-08-25T12:00:00Z'))
    const { container, unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    await act(async () => {
      await jest.advanceTimersByTimeAsync(3_600_000)
    })
    expect(global.fetch).not.toHaveBeenCalled()
    expect(board()).toHaveAttribute('data-status', 'upcoming')
    // No score yet: dashes, never zeros.
    expect(scores()).toEqual(['pending', 'pending'])
    expect(container.querySelector('#live-boxscore')).toBeNull()
    expect(screen.getByRole('link', { name: /Detroit Pistons/ })).toHaveAttribute('href', '/teams/DET')
    unmount()
  })

  it('renders score, period, clock and ESPN win probability labelled as ESPN when in progress', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:45:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(
      jsonResponse({
        header: {
          id: '401800001',
          competitions: [
            {
              status: {
                displayClock: '4:12',
                period: 3,
                type: { state: 'in', completed: false },
              },
              competitors: [
                { homeAway: 'home', score: '87' },
                { homeAway: 'away', score: '90' },
              ],
            },
          ],
        },
        winprobability: [{ homeWinPercentage: 0.874, playId: '1' }],
      }),
    )

    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})

    expect(screen.getByText('Live')).toBeInTheDocument()
    expect(screen.getByText('Q3 · 4:12')).toBeInTheDocument()
    expect(board()).toHaveAttribute('data-status', 'live')
    expect(scores()).toEqual(['90', '87'])
    expect(document.querySelector('[data-state-note]')).toHaveTextContent('Points by period are not available')
    // ESPN's number, verbatim, and labelled as ESPN's — the frontend never
    // computes a probability of its own.
    expect(screen.getByText('ESPN win probability')).toBeInTheDocument()
    expect(screen.getByText('BOS 87.4%')).toBeInTheDocument()
    unmount()
  })

  it('shows both teams\' live player lines, DNP rows, and the update time; a failed poll marks the feed delayed', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:45:00Z'))
    const team = (id: string, abbreviation: string, athletes: unknown[]) => ({
      team: { id, abbreviation, displayName: abbreviation },
      statistics: [{ names: ['MIN', 'PTS', 'REB', 'AST'], athletes, totals: ['', '10', '4', '2'] }],
    })
    const payload = {
      header: { id: '401800001', competitions: [{ status: { displayClock: '4:12', period: 3, type: { state: 'in', completed: false } },
        competitors: [{ homeAway: 'home', score: '87' }, { homeAway: 'away', score: '90' }] }] },
      boxscore: { players: [
        team('1', 'DET', [{ athlete: { id: '11', displayName: 'Det Starter' }, starter: true, stats: ['20', '10', '4', '2'] },
          { athlete: { id: '12', displayName: 'Det Bench' }, didNotPlay: true, reason: 'COACH\'S DECISION', stats: [] }]),
        team('2', 'BOS', [{ athlete: { id: '21', displayName: 'Bos Starter' }, stats: ['18', '', '3', '1'] }]),
      ] },
    }
    ;(global.fetch as jest.Mock).mockResolvedValue(jsonResponse(payload))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    const box = document.getElementById('live-boxscore')!
    expect(box).toHaveTextContent('Det Starter')
    expect(box).toHaveTextContent('Bos Starter')
    expect(box).toHaveTextContent("Did not play: Det Bench (COACH'S DECISION)")
    expect(screen.getAllByRole('region', { name: /player box score/ })).toHaveLength(2)
    expect(box.querySelector('[data-live-box-updated]')).toHaveTextContent('Updated Oct 20, 2026, 11:45 PM UTC')
    // A missing stat is a dash, never a zero.
    expect(screen.getByRole('region', { name: 'BOS player box score' })).toHaveTextContent('—')

    ;(global.fetch as jest.Mock).mockRejectedValue(new Error('offline'))
    await act(async () => { await jest.advanceTimersByTimeAsync(45_000) })
    expect(document.querySelector('[data-live-box-updated]')).toHaveTextContent('Feed delayed · last updated Oct 20, 2026, 11:45 PM UTC')
    unmount()
  })

  it('a final game not yet archived shows its final box score under #player-box-scores', async () => {
    jest.setSystemTime(new Date('2026-10-21T02:30:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(jsonResponse({
      header: { id: '401800001', competitions: [{ status: { type: { state: 'post', completed: true } },
        competitors: [{ homeAway: 'home', score: '112' }, { homeAway: 'away', score: '104' }] }] },
      boxscore: { players: [
        { team: { id: '1', abbreviation: 'DET', displayName: 'DET' }, statistics: [{ names: ['MIN', 'PTS', 'REB', 'AST'], athletes: [{ athlete: { id: '11', displayName: 'Det Final' }, stats: ['30', '22', '5', '4'] }], totals: [] }] },
        { team: { id: '2', abbreviation: 'BOS', displayName: 'BOS' }, statistics: [{ names: ['MIN', 'PTS', 'REB', 'AST'], athletes: [{ athlete: { id: '21', displayName: 'Bos Final' }, stats: ['31', '25', '7', '6'] }], totals: [] }] },
      ] },
    }))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(screen.getByRole('heading', { name: 'Final boxscore' })).toBeInTheDocument()
    const box = document.getElementById('player-box-scores')!
    expect(box).toHaveTextContent('Det Final')
    expect(box).toHaveTextContent('Bos Final')
    expect(global.fetch).toHaveBeenCalledTimes(1)
    unmount()
  })

  it('says player stats are unavailable when a live summary carries no box score', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:45:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(jsonResponse({ header: { id: '401800001',
      competitions: [{ status: { period: 1, type: { state: 'in', completed: false } }, competitors: [] }] } }))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(within(document.getElementById('live-boxscore')!).getByRole('status')).toHaveTextContent('Player stats are unavailable from ESPN right now')
    unmount()
  })

  it('shows published periods only when they add up to the score', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:45:00Z'))
    const payload = (home: number[]) => jsonResponse({ header: { id: '401800001', competitions: [{
      status: { period: 2, displayClock: '1:00', type: { state: 'in', completed: false } },
      competitors: [{ homeAway: 'home', score: '50', linescores: home.map((v) => ({ displayValue: String(v) })) },
        { homeAway: 'away', score: '0', linescores: [{ value: 0 }, { value: 0 }] }] }] } })
    ;(global.fetch as jest.Mock).mockResolvedValue(payload([30, 20]))
    const first = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(screen.getByRole('columnheader', { name: 'Q2' })).toBeInTheDocument()
    expect(board().querySelector('[data-side="home"]')).toHaveTextContent('302050')
    // A real zero stays a zero.
    expect(scores()).toEqual(['0', '50'])
    first.unmount()
    ;(global.fetch as jest.Mock).mockResolvedValue(payload([30, 10]))
    const second = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(screen.queryByRole('columnheader', { name: 'Q2' })).toBeNull()
    second.unmount()
  })

  it('says a postponed game was postponed, with no score', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:45:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(jsonResponse({ header: { id: '401800001',
      competitions: [{ status: { type: { state: 'post', completed: false } }, competitors: [{ homeAway: 'home', score: '0' }, { homeAway: 'away', score: '0' }] }] } }))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(board()).toHaveAttribute('data-status', 'postponed')
    expect(document.querySelector('[data-game-status]')).toHaveTextContent('Postponed')
    expect(scores()).toEqual(['pending', 'pending'])
    expect(screen.queryByText(/Final —/)).toBeNull()
    unmount()
  })

  it('never calls a passed tip-off upcoming when nothing confirms it', async () => {
    jest.setSystemTime(new Date('2026-10-22T12:00:00Z'))
    ;(global.fetch as jest.Mock).mockRejectedValue(new Error('offline'))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(board()).toHaveAttribute('data-status', 'unconfirmed')
    expect(document.querySelector('[data-state-note]')).toHaveTextContent('could not be confirmed')
    expect(scores()).toEqual(['pending', 'pending'])
    unmount()
  })

  it('treats a game still listed as not started hours later as unconfirmed', async () => {
    jest.setSystemTime(new Date('2026-10-21T12:00:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(jsonResponse({ header: { id: '401800001',
      competitions: [{ status: { type: { state: 'pre', completed: false } }, competitors: [] }] } }))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(board()).toHaveAttribute('data-status', 'unconfirmed')
    unmount()
  })

  it('drops an unconfirmed live score and keeps the box marked delayed', async () => {
    jest.setSystemTime(new Date('2026-10-20T23:45:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValueOnce(jsonResponse({ header: { id: '401800001', competitions: [{
      status: { period: 1, type: { state: 'in', completed: false } }, competitors: [{ homeAway: 'home', score: '10' }, { homeAway: 'away', score: '8' }] }] } }))
      .mockRejectedValue(new Error('offline'))
    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})
    expect(scores()).toEqual(['8', '10'])
    await act(async () => { await jest.advanceTimersByTimeAsync(45_000) })
    expect(board()).toHaveAttribute('data-status', 'unconfirmed')
    expect(scores()).toEqual(['pending', 'pending'])
    expect(document.querySelector('[data-state-note]')).toHaveTextContent('score feed is not responding')
    expect(document.querySelector('[data-live-box-updated]')).toHaveTextContent('Feed delayed')
    unmount()
  })

  it('shows the archive hand-off line after the final buzzer, then stops polling', async () => {
    jest.setSystemTime(new Date('2026-10-21T02:30:00Z'))
    ;(global.fetch as jest.Mock).mockResolvedValue(
      jsonResponse({
        header: {
          id: '401800001',
          competitions: [
            {
              status: { type: { state: 'post', completed: true } },
              competitors: [
                { homeAway: 'home', score: '112' },
                { homeAway: 'away', score: '104' },
              ],
            },
          ],
        },
      }),
    )

    const { unmount } = render(strip('2026-10-20T23:00:00+00:00'))
    await act(async () => {})

    expect(
      screen.getByText(/the archive page updates with the next data refresh/i),
    ).toBeInTheDocument()
    expect(board()).toHaveAttribute('data-status', 'final')
    expect(scores()).toEqual(['104', '112'])
    expect(global.fetch).toHaveBeenCalledTimes(1)

    await act(async () => {
      await jest.advanceTimersByTimeAsync(3_600_000)
    })
    expect(global.fetch).toHaveBeenCalledTimes(1)
    unmount()
  })
})
