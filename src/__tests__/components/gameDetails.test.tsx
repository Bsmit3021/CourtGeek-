/** Synthetic games, estimates and results test boundaries; they are never published. */
import { render, screen, within } from '@testing-library/react'

import { GameProjections } from '@/components/game/GameProjections'
import { PredictionTiming } from '@/components/game/PredictionTiming'
import { SavedPrediction } from '@/components/game/SavedPrediction'
import { Scoreboard } from '@/components/game/Scoreboard'
import type { LiveRecord } from '@/lib/artifacts'
import type { Cell, PublicGame, PublicPlayer } from '@/lib/betaForecastSchema'
import type { PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { GameBoxScore } from '@/lib/espn'
import { savedOutcome, savedPlayerComparison } from '@/lib/gameComparison'
import type { ArchiveGame } from '@/lib/history'

const cell = (value: number | null, reason: string | null = null): Cell => ({ value, reason })
const player = (id: string, team: string, over: Partial<PublicPlayer> = {}): PublicPlayer => ({
  athlete_id: id, name: `Player ${id}`, team, opponent: team === 'HOU' ? 'PHI' : 'HOU', participation: 0.9,
  minutes: cell(30), stats: { pts: cell(18.4), reb: cell(0), ast: cell(null, 'opponent_history_stale') }, reasons: [], ...over,
})
const nothing = { participation: null, minutes: cell(null, 'no_history'), stats: { pts: cell(null, 'no_history'), reb: cell(null, 'no_history'), ast: cell(null, 'no_history') } }
const snapshot = (over: Partial<PublicGame> = {}): PublicGame => ({
  game_id: 'g', fixture: 'PHI @ HOU', home: 'HOU', away: 'PHI', tipoff_utc: '2026-11-29T01:30:00Z',
  timing: { mode: 'pregame', issued_at_utc: '2026-11-28T17:00:00Z', note: null },
  players: [player('1', 'HOU'), player('2', 'PHI'), player('3', 'PHI'), player('4', 'PHI', nothing)], ...over,
})
const game = { id: 'g', date: '2026-11-29T01:30:00+00:00', home: 'HOU', away: 'PHI', home_score: 131, away_score: 93 } as ArchiveGame
const row = { game_id: 'g', tipoff_utc: '2026-11-29T01:30:00+00:00', generated_at: '2026-08-16T15:00:00+00:00', model_version: 'm1',
  home_team: 'HOU', away_team: 'PHI', lead_hours: 2500, p_home: 0.6227, exp_margin: 4.4, exp_total: 217.3, home_won: true, margin: 38, total: 224, clv: null }
const record = (over: Partial<typeof row> = {}) => ({ games: [{ ...row, ...over }] }) as unknown as LiveRecord
const history = { players: { 'espn:1': { observations: [{ game_id: 'g', minutes: 33, pts: 0, reb: 7, ast: 2 }] } } } as unknown as PlayerHistoryArtifact
const line = (id: string, over: object) => ({ id, name: id, didNotPlay: false, stats: {}, ...over })
const box = { gameId: 'g', teams: [{ players: [line('2', { didNotPlay: true }), line('1', { stats: { MIN: '99', PTS: '99' } })] }] } as unknown as GameBoxScore

describe('saved game prediction', () => {
  test('is compared only when it was saved before tip-off and agrees with the result', () => {
    expect(savedOutcome(game, record())).toMatchObject({ status: 'matched', pHome: 0.6227, margin: 38, total: 224, homeWon: true })
    expect(savedOutcome(game, null)).toEqual({ status: 'none' })
    expect(savedOutcome({ ...game, id: 'other' }, record())).toEqual({ status: 'none' })
  })
  test.each([
    ['saved after tip-off', { generated_at: '2026-11-29T02:00:00+00:00' }], ['no save time', { generated_at: '' }],
    ['different margin', { margin: 3 }], ['different total', { total: 200 }], ['sides swapped', { home_team: 'PHI', away_team: 'HOU' }],
    ['wrong winner', { home_won: false }],
  ])('refuses one with %s', (_name, change) => {
    expect(savedOutcome(game, record(change))).toEqual({ status: 'mismatch' })
  })
})

describe('saved player estimates', () => {
  const view = savedPlayerComparison(game, { game: snapshot() }, history, box)!
  test('take actual lines from history first, then the box score, and never guess', () => {
    expect(view.rows.map((r) => r.actual)).toEqual([
      { status: 'played', source: 'history', min: 33, pts: 0, reb: 7, ast: 2 },
      { status: 'did_not_play' }, { status: 'not_recorded' }, { status: 'not_recorded' },
    ])
    expect(savedPlayerComparison(game, { game: snapshot() }, null, box)!.rows[0].actual).toMatchObject({ source: 'box_score', pts: 99, reb: null })
    expect(savedPlayerComparison(game, { game: snapshot() }, null, { ...box, gameId: 'x' })!.rows[0].actual).toEqual({ status: 'not_recorded' })
  })
  test('need a snapshot of the same game, issued before it', () => {
    expect(savedPlayerComparison(game, null, history, box)).toBeNull()
    expect(savedPlayerComparison(game, { game: snapshot({ game_id: 'x' }) }, history, box)).toBeNull()
    expect(savedPlayerComparison(game, { game: snapshot({ home: 'PHI', away: 'HOU' }) }, history, box)).toBeNull()
    expect(savedPlayerComparison(game, { game: snapshot({ timing: { mode: 'pregame', issued_at_utc: '2026-11-29T03:00:00Z', note: null } }) }, history, box)).toBeNull()
  })

  const show = (outcome = savedOutcome(game, record()), players: typeof view | null = view) =>
    render(<SavedPrediction outcome={outcome} players={players} game={{ id: 'g', date: game.date, home: 'HOU', away: 'PHI' }} />)

  test('label saved figures and actual results apart', () => {
    show()
    expect(screen.getByRole('columnheader', { name: 'Saved before' })).toBeInTheDocument()
    expect(document.querySelector('[data-outcome-row="win"]')).toHaveTextContent('Chance HOU wins62.3%HOU won')
    expect(document.querySelector('[data-outcome-row="margin"]')).toHaveTextContent('+4.4+38')
    expect(document.querySelector('[data-saved-outcome]')).toHaveTextContent('days before tip-off')
    const first = document.querySelector('[data-compared-player="1"]') as HTMLElement
    expect(first.querySelector('[data-stat="pts"]')).toHaveTextContent('Actual 0Est 18.4')
    expect(first.querySelector('[data-stat="ast"]')).toHaveTextContent('Actual 2Est —')
    expect(within(first).getByRole('link')).toHaveAttribute('href', '/players/espn/1?from=g')
    expect(document.querySelector('[data-compared-player="2"]')).toHaveTextContent('Did not play')
    expect(document.querySelector('[data-compared-player="3"]')).toHaveTextContent('No recorded line')
    expect(document.querySelector('[data-compared-player="4"]')).toBeNull()
    expect(screen.getByText(/1 listed players had no saved estimate/)).toBeInTheDocument()
  })
  test('say plainly when there is nothing saved or it disagrees', () => {
    show({ status: 'none' }, null)
    expect(document.querySelector('[data-saved-outcome="none"]')).toHaveTextContent('nothing to compare')
    expect(document.querySelector('[data-saved-players="none"]')).toHaveTextContent('None are rebuilt afterwards')
    expect(document.querySelector('table')).toBeNull()
  })
  test('say a disagreeing record is not compared', () => {
    show({ status: 'mismatch' }, null)
    expect(document.querySelector('[data-saved-outcome="mismatch"]')).toHaveTextContent('not compared')
  })
})

describe('game projections before a result', () => {
  const teams = [{ abbreviation: 'PHI', name: 'Philadelphia 76ers' }, { abbreviation: 'HOU', name: 'Houston Rockets' }]
  test('list each team with issue time, conditioning and who has no estimate', () => {
    jest.useFakeTimers({ now: new Date('2026-11-28T20:00:00Z') })
    render(<GameProjections projected={snapshot()} published tipoff={game.date} teams={teams} />)
    expect(screen.getByRole('heading', { name: /Player projections · estimates, not results/ })).toBeInTheDocument()
    expect(document.querySelectorAll('[data-projection-team]')).toHaveLength(2)
    expect(document.querySelector('[data-projection-team="PHI"] [data-no-estimate]')).toHaveTextContent('No estimate: Player 4.')
    expect(document.querySelector('[data-conditions]')).toHaveTextContent('assume the player appears')
    expect(screen.getByText(/Issued Sat, Nov 28/)).toBeInTheDocument()
    expect(document.querySelector('[data-stale]')).toBeNull()
    expect(screen.getByRole('link', { name: /Search and sort/ })).toHaveAttribute('href', '/forecast?game=g')
    jest.useRealTimers()
  })
  test.each([[true, 'No player projections are published for this game'], [false, 'not published right now']])('say why none are shown', (published, text) => {
    render(<GameProjections projected={null} published={published} tipoff={game.date} teams={teams} />)
    expect(document.querySelector('[data-projections="none"]')).toHaveTextContent(
      'Player projections generally appear within 14 hours of tip-off, subject to successful publication.')
    expect(screen.getByRole('status')).toHaveTextContent(text)
    expect(document.querySelector('table')).toBeNull()
  })
  test.each([
    ['2026-11-29T02:00:00Z', 'started'], ['2026-11-28T20:00:00Z', 'publication'],
  ])('a reader at %s is told it is %s', (now, kind) => {
    jest.useFakeTimers({ now: new Date(now) })
    render(<PredictionTiming issuedAt={kind === 'publication' ? '2026-11-25T00:00:00Z' : '2026-11-28T17:00:00Z'} tipoff={game.date} />)
    expect(document.querySelectorAll('[data-stale]')).toHaveLength(1)
    expect(document.querySelector(`[data-stale="${kind}"]`)).toBeInTheDocument()
    jest.useRealTimers()
  })
})

describe('final scoreboard', () => {
  const side = (abbreviation: string, href: string | null) => ({ abbreviation, name: `${abbreviation} Club`, href })
  test('shows periods, running score, a marked winner and links current teams only', () => {
    render(<Scoreboard away={side('SEA', null)} home={side('HOU', '/teams/HOU')} status="final" running
      score={{ away: 93, home: 131 }} periods={{ away: [26, 24, 25, 18], home: [36, 26, 31, 38] }} />)
    expect(screen.getByRole('columnheader', { name: 'Q4' })).toBeInTheDocument()
    expect(document.querySelector('[data-running-score]')).toHaveTextContent('26–3650–6275–9393–131')
    expect(document.querySelector('[data-side="home"]')).toHaveTextContent('131 winner')
    expect(screen.getAllByRole('link')).toHaveLength(1)
  })
  test('labels overtime', () => {
    render(<Scoreboard away={side('A', null)} home={side('B', null)} status="final"
      score={{ away: 12, home: 10 }} periods={{ away: [2, 2, 2, 2, 4], home: [2, 2, 2, 2, 2] }} />)
    expect(screen.getByRole('columnheader', { name: 'OT' })).toBeInTheDocument()
  })
})
