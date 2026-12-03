'use client'

import { useCallback, useEffect, useState } from 'react'

import { choice } from '@/components/predictions/controls'
import { GamePanel, type GamePublication } from '@/components/predictions/GamePanel'
import { PlayerPanel } from '@/components/predictions/PlayerPanel'
import { DailyPropPerformance } from '@/components/predictions/DailyPropPerformance'
import type { PropPerformance } from '@/lib/dailyPropPerformance'
import type { PublicResult } from '@/lib/betaForecastSchema'
import { PROJECTION_TIMING } from '@/lib/playerProjection'

type View = 'players' | 'games'

/** The current time, read after mount and each minute: a static page cannot know it. */
function useNow(): number | null {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => {
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(timer)
  }, [])
  return now
}

/**
 * Player estimates and game predictions, kept apart. The choice (and a linked
 * game) is held in the URL.
 */
export function PredictionsView({ players, games, performance }: { players: PublicResult; games: GamePublication | null; performance?: PropPerformance }) {
  const now = useNow()
  const [view, setView] = useState<View>('players')
  const [game, setGame] = useState('')
  const restore = useCallback(() => {
    const query = new URLSearchParams(window.location.search)
    setView(query.get('view') === 'games' ? 'games' : 'players')
    setGame(query.get('game') ?? '')
  }, [])
  useEffect(() => {
    restore()
    window.addEventListener('popstate', restore)
    return () => window.removeEventListener('popstate', restore)
  }, [restore])
  const select = (next: View) => {
    if (next === view) return
    const url = new URL(window.location.href)
    if (next === 'games') url.searchParams.set('view', 'games')
    else url.searchParams.delete('view')
    window.history.pushState(null, '', url)
    setView(next)
  }

  return (
    <div>
      <header className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1">
        <h1 className="text-2xl">Predictions</h1>
        <p role="note" data-testid="experimental-note" className="mt-1 max-w-3xl text-xs leading-relaxed text-[var(--text-secondary)]">
          Estimates, not results. Player estimates are experimental: testing was inconclusive, so no accuracy is claimed.
        </p>
        </div>
        {performance ? <DailyPropPerformance performance={performance} now={now} /> : null}
      </header>
      <div role="group" aria-label="Prediction type" className="mb-3 flex flex-wrap gap-1">
        {([['players', 'Player projections'], ['games', 'Game predictions']] as const).map(([key, text]) => (
          <button key={key} type="button" data-testid={`view-${key}`} aria-pressed={view === key} className={choice(view === key)}
            onClick={() => select(key)}>{text}</button>
        ))}
      </div>
      {/* Both stay mounted so each keeps its filters while the other is shown. */}
      <div hidden={view !== 'players'} data-panel="players">
        {players.status === 'ok' ? <PlayerPanel forecast={players.forecast} now={now} initialGame={game} /> : (
          <p data-testid="forecast-unavailable" className="card p-4 text-sm text-[var(--text-secondary)]">
            No player projections are published right now. {PROJECTION_TIMING}
          </p>
        )}
      </div>
      <div hidden={view !== 'games'} data-panel="games">
        {games ? <GamePanel publication={games} now={now} /> : (
          <p data-games-unavailable className="card p-4 text-sm text-[var(--text-secondary)]">No game predictions are published right now.</p>
        )}
      </div>
    </div>
  )
}
