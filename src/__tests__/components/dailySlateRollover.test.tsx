import { act, render, screen } from '@testing-library/react'

import { DailySlate } from '@/components/schedule/DailySlate'
import type { GameForecast } from '@/lib/artifacts'

jest.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }))
jest.mock('@/components/live/LiveScores', () => ({ useLiveScoreboard: () => ({ scores: {}, status: 'ok' }) }))

const game = (id: string, date: string): GameForecast => ({
  game_id: id, date_utc: date, venue: 'X', neutral_site: false,
  home: { team_id: 2, name: 'Boston Celtics', abbreviation: 'BOS', conference: 'East', logo: null, elo: 1500 },
  away: { team_id: 8, name: 'Detroit Pistons', abbreviation: 'DET', conference: 'East', logo: null, elo: 1500 },
  p_home: 0.5, p_away: 0.5, exp_margin: 0, exp_total: 220, exp_home_score: 110, exp_away_score: 110, margin_sd: 12, total_sd: 20,
})
const GAMES = [game('wed', '2026-11-12T00:00:00Z'), game('thu', '2026-11-13T00:30:00Z')] // 7:00 PM Wed, 7:30 PM Thu ET

afterEach(() => { jest.useRealTimers(); window.history.replaceState(null, '', '/') })

test('an open Games page with no chosen date moves to the new NBA day at exactly 1:00 AM ET', () => {
  jest.useFakeTimers()
  jest.setSystemTime(new Date('2026-11-12T05:59:30Z')) // 00:59:30 EST Thu: still Wednesday's slate
  window.history.replaceState(null, '', '/games')
  render(<DailySlate games={GAMES} initialDay="2026-11-11" />)
  expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Wednesday, November 11')
  act(() => { jest.advanceTimersByTime(31_000) }) // 01:00:01
  expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Thursday, November 12')
})

test('a reader who chose a date keeps it across 1:00 AM', () => {
  jest.useFakeTimers()
  jest.setSystemTime(new Date('2026-11-12T05:59:30Z'))
  window.history.replaceState(null, '', '/games?date=2026-11-11')
  render(<DailySlate games={GAMES} initialDay="2026-11-11" />)
  act(() => { jest.advanceTimersByTime(31_000) })
  expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Wednesday, November 11')
})
