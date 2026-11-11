import { render, screen } from '@testing-library/react'

import { ScoreCard, scorePhase } from '@/components/schedule/ScoreCard'
import type { GameForecast } from '@/lib/artifacts'
import type { LiveScore } from '@/lib/espnLive'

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
    expect(screen.getByText(/11\/11 · 7:00 PM ET/)).toBeInTheDocument()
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
})
