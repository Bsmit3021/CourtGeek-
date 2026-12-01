/** Synthetic box score; never published. */
import { render, screen, within } from '@testing-library/react'

import { boxColumns, PlayerBoxScores } from '@/components/players/PlayerBoxScores'
import type { GameBoxScore } from '@/lib/espn'

const labels = ['MIN', 'PTS', 'FG', '3PT', 'FT', 'REB', 'AST', 'TO', '+/-']
const values = ['11', '8', '3-8', '0-0', '2-2', '5', '1', '0', '+2']
const stats = Object.fromEntries(labels.map((label, i) => [label, values[i]]))
const box: GameBoxScore = { gameId: '1', teams: [{ teamId: '1', abbreviation: 'AAA', displayName: 'Aaa Team', logo: null,
  labels, totals: stats, leaders: [], players: [{ id: '9', provider: 'espn', name: 'QA Guard', shortName: 'Q. Guard', position: 'G',
    jersey: null, starter: true, didNotPlay: false, reason: null, stats }] }] }

test('points, rebounds and assists come before the shooting splits, with their own values', () => {
  render(<PlayerBoxScores box={box} gameDate="2026-11-30T00:00:00Z" enableProfiles={false} />)
  const rows = within(screen.getByRole('table')).getAllByRole('row')
  expect(within(rows[0]).getAllByRole('columnheader').map((c) => c.textContent))
    .toEqual(['Player', 'MIN', 'PTS', 'REB', 'AST', 'FG', '3PT', 'FT', 'TO', '+/-'])
  for (const row of rows.slice(1)) {
    expect(within(row).getAllByRole('cell').slice(1).map((c) => c.textContent))
      .toEqual(['11', '8', '5', '1', '3-8', '0-0', '2-2', '0', '+2'])
  }
})

test('a column ESPN does not publish is not invented, and an unfamiliar layout is left alone', () => {
  expect(boxColumns(['MIN', 'FG', 'AST', 'PTS'])).toEqual(['MIN', 'PTS', 'AST', 'FG'])
  expect(boxColumns(['MIN', 'AST', 'PTS'])).toEqual(['MIN', 'AST', 'PTS'])
})
