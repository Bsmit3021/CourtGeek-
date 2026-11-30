/** Synthetic games; never published. */
import { fireEvent, render, screen, within } from '@testing-library/react'
import { PlayerTrends } from '@/components/players/PlayerTrends'
import { TrendingPlayers } from '@/components/today/TrendingPlayers'
import type { TrendGame } from '@/lib/playerTrends'
import type { TrendingByStat, TrendingPlayer } from '@/lib/trendingPlayers'

const games: TrendGame[] = Array.from({ length: 21 }, (_, i) => ({ pts: i < 11 ? 10 : 15, reb: i < 11 ? 8 : 5, ast: i % 2 ? 4 : 4 }))
const row = (table: string, stat: string) => document.querySelector(`[data-${table}-row="${stat}"]`)!

test('a profile states each trend in words, signs and both averages', () => {
  render(<PlayerTrends games={games} />)
  expect(screen.getByRole('heading', { name: 'Performance trends' })).toBeInTheDocument()
  expect(document.querySelector('[data-trend-period]')).toHaveTextContent('Latest 10 appearances against the 10 before them, from the latest 20.')
  expect(row('trend', 'pts')).toHaveTextContent('PTS▲Trending Up+5.015.010.0')
  expect(row('trend', 'reb')).toHaveTextContent('REB▼Trending Down−3.05.08.0')
  expect(row('trend', 'ast')).toHaveTextContent('AST■No Clear Trend0.04.04.0')
  expect(screen.getByRole('img', { name: 'Points, 5-game average: from 10.0 to 15.0, between 10.0 and 15.0' })).toBeInTheDocument()
  expect(document.body.textContent).not.toMatch(/probab|confidence|score of|rating|predicted/i)
})

test('consistency shows typical ranges and keeps history apart from uncertainty', () => {
  render(<PlayerTrends games={games} />)
  expect(row('consistency', 'pts')).toHaveTextContent('PTS12.510–1510–152.620')
  expect(row('consistency', 'ast')).toHaveTextContent('AST44–44–40.020')
  expect(document.querySelector('[data-typical-ranges]')).toHaveTextContent('Points: the middle half of 20 games ran from 10 to 15 (width 5).')
  expect(document.querySelector('#consistency')).toHaveTextContent('not the uncertainty of a prediction')
  expect(document.querySelector('#consistency')).toHaveTextContent('No single consistency score')
})

test('an odd sample says which game was left out', () => {
  render(<PlayerTrends games={games.slice(0, 11)} />)
  expect(document.querySelector('[data-trend-period]')).toHaveTextContent('Latest 5 appearances against the 5 before them, from the latest 11. The oldest of those is left out')
})

test('short and incomplete histories are named, with no invented numbers', () => {
  const view = render(<PlayerTrends games={games.slice(0, 6)} />)
  for (const stat of ['pts', 'reb', 'ast']) {
    expect(row('trend', stat)).toHaveTextContent('Insufficient history — needs 10 completed appearances, has 6')
    expect(row('consistency', stat).querySelectorAll('td')).toHaveLength(1)
  }
  expect(screen.queryByRole('img')).toBeNull()
  view.rerender(<PlayerTrends games={games.map((g, i) => (i === 20 ? { ...g, pts: null } : g))} />)
  expect(row('trend', 'pts')).toHaveTextContent('1 of the latest 20 appearances lacks a value')
  expect(row('trend', 'reb')).toHaveTextContent('Trending Down')
})

const player = (athleteId: string, name: string, change: number): TrendingPlayer => ({ athleteId, name, team: 'BOS', change,
  recentAverage: 15 + change, previousAverage: 15, window: 5, values: [15, 15, 15, 15, 15, 0, 20, 20, 20, 20], lastPlayed: '2026-11-28T00:00:00Z' })
const stat = (improving: TrendingPlayer[], declining: TrendingPlayer[], eligible = 4) => ({ listed: 30, eligible,
  counts: { improving: improving.length, stable: eligible - improving.length - declining.length, declining: declining.length }, improving, declining })
const data: TrendingByStat = {
  pts: stat([player('1', 'Point Riser', 4.2)], [player('2', 'Point Faller', -3)]),
  reb: stat([], [player('3', 'Board Faller', -1.5)]),
  ast: stat([], [], 0),
}
const show = () => render(<TrendingPlayers data={data} teamNames={{ BOS: 'Boston Celtics' }} teamLogos={{ BOS: null }}
  published="Nov 29, 9:16 PM ET" through="Nov 28" />)

test('Trending players filters by statistic and labels population, sample and freshness', () => {
  show()
  const improving = () => document.querySelector('[data-trending-list="improving"]') as HTMLElement | null
  expect(document.querySelector('[data-trending-population]')).toHaveTextContent('4 of 30 roster-listed players qualify')
  expect(within(improving()!).getByRole('link')).toHaveAttribute('href', '/players/espn/1#performance-trends')
  expect(improving()).toHaveTextContent('Point Riser')
  expect(improving()).toHaveTextContent('Latest 19.2 · before 15.0 · 5 games each')
  expect(improving()).toHaveTextContent('last 11/27')
  expect(improving()!.querySelector('[data-trend-change]')).toHaveTextContent('▲+4.2')
  expect(document.querySelector('[data-trending-list="declining"] [data-trend-change]')).toHaveTextContent('▼−3.0')
  expect(screen.getAllByRole('img', { name: /^Points by game, oldest first: 15, 15/ })).toHaveLength(2)
  expect(document.querySelector('[data-trending-freshness]')).toHaveTextContent('published Nov 29, 9:16 PM ET, with games through Nov 28')

  fireEvent.click(screen.getByRole('button', { name: 'Rebounds' }))
  expect(screen.getByRole('button', { name: 'Rebounds' })).toHaveAttribute('aria-pressed', 'true')
  expect(improving()).toBeNull()
  expect(document.querySelector('[data-trending-empty="improving"]')).toHaveTextContent('No eligible player on these teams is trending up in rebounds.')
  expect(screen.getByText('Board Faller')).toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: 'Assists' }))
  expect(document.querySelector('[data-trending-insufficient]')).toHaveTextContent('Not enough history yet')
  expect(screen.queryByRole('list')).toBeNull()
  expect(document.body.textContent).not.toMatch(/sportsbook|line|odds|probab/i)
})
