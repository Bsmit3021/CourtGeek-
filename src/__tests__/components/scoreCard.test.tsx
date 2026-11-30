import { render, screen } from '@testing-library/react'

import { ScoreCard, scorePhase } from '@/components/schedule/ScoreCard'
import type { GameForecast } from '@/lib/artifacts'
import type { LiveScore } from '@/lib/espnLive'
import { gameStatus, statusBucket } from '@/lib/gameStatus'

const GAME: GameForecast = {
  game_id: '1', date_utc: '2026-11-12T00:00:00+00:00', venue: 'TD Garden', neutral_site: false,
  home: { team_id: 2, name: 'Boston Celtics', abbreviation: 'BOS', conference: 'Eastern Conference', logo: null, elo: 1582 },
  away: { team_id: 8, name: 'Detroit Pistons', abbreviation: 'DET', conference: 'Eastern Conference', logo: null, elo: 1588 },
  p_home: 0.571, p_away: 0.429, exp_margin: 2.8, exp_total: 217.4, exp_home_score: 110.1, exp_away_score: 107.3,
  margin_sd: 13.1, total_sd: 20.4,
}
const row = (over: Partial<LiveScore>): LiveScore => ({
  id: '1', state: 'in', completed: false, period: 2, displayClock: '4:12', homeScore: 50, awayScore: 47, startUtc: GAME.date_utc, ...over,
})

describe('ScoreCard', () => {
  it('shows names, tip time and win odds before tip-off, never a placeholder 0', () => {
    const { container } = render(<ScoreCard game={GAME} />)
    expect(screen.getByText('Detroit Pistons')).toBeInTheDocument()
    expect(screen.getByText('Boston Celtics')).toBeInTheDocument()
    expect(screen.getByText('7:00 PM ET')).toBeInTheDocument()
    expect(screen.getByText('Upcoming')).toBeInTheDocument()
    expect(screen.getByText('BOS · Win 57%')).toBeInTheDocument()
    expect(container.querySelectorAll('[data-score="pending"]')).toHaveLength(2)
    expect(screen.queryByText('0')).toBeNull()
  })

  it('shows the live score and clock', () => {
    render(<ScoreCard game={GAME} live={row({})} />)
    expect(screen.getByText('47')).toBeInTheDocument()
    expect(screen.getByText('50')).toBeInTheDocument()
    expect(screen.getByText(/4:12/)).toBeInTheDocument()
  })

  it('classifies phases; a postponed game is not final', () => {
    expect(scorePhase(undefined)).toBe('upcoming')
    expect(scorePhase(row({}))).toBe('live')
    expect(scorePhase(row({ state: 'post', completed: true }))).toBe('final')
    expect(scorePhase(row({ state: 'post', completed: false }))).toBe('upcoming')
  })

  it('names the state in the link a screen reader hears', () => {
    render(<ScoreCard game={GAME} live={row({ state: 'post', completed: true, homeScore: 110, awayScore: 99 })} />)
    // The name is the card's own content: time, state, both sides, scores and the winner.
    const card = screen.getByRole('link', { name: /Match detail$/ })
    expect(card).toHaveAttribute('href', '/games/1')
    expect(card).toHaveAccessibleName(/7:00 PM ET.*Final.*Detroit Pistons.*99.* at .*Boston Celtics.*110.*winner.*Match detail/)
    expect(card).not.toHaveAccessibleName(/Pistons.*winner.* at /)
    expect(screen.getByRole('link', { name: 'Boxscore' })).toHaveAttribute('href', '/games/1#player-box-scores')
  })

  it('never calls a passed tip-off upcoming when the scoreboard does not list it', () => {
    const tip = Date.parse(GAME.date_utc)
    expect(gameStatus(undefined, GAME.date_utc, null, 'loading')).toBe('scheduled')
    expect(gameStatus(undefined, GAME.date_utc, tip - 60_000, 'ok')).toBe('upcoming')
    expect(gameStatus(undefined, GAME.date_utc, tip + 60_000, 'loading')).toBe('checking')
    expect(gameStatus(undefined, GAME.date_utc, tip + 60_000, 'ok')).toBe('unconfirmed')
    expect(gameStatus(undefined, GAME.date_utc, tip + 60_000, 'unavailable')).toBe('unconfirmed')
    expect(gameStatus(row({ state: 'post', completed: false }), GAME.date_utc, tip + 60_000, 'ok')).toBe('postponed')
    expect(gameStatus(row({ state: 'pre' }), GAME.date_utc, tip + 60_000, 'ok')).toBe('upcoming')
    expect([statusBucket('postponed'), statusBucket('scheduled'), statusBucket('checking'), statusBucket('unconfirmed')])
      .toEqual(['upcoming', 'upcoming', null, null])
  })
})
