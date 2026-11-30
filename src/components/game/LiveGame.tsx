'use client'

import { useCallback, useEffect, useState } from 'react'

import { Scoreboard, type ScoreboardSide } from '@/components/game/Scoreboard'
import { TeamTotals } from '@/components/game/TeamTotals'
import { useVisibilityPolling } from '@/components/live/useVisibilityPolling'
import { PlayerBoxScores } from '@/components/players/PlayerBoxScores'
import type { GameBoxScore } from '@/lib/espn'
import {
  fetchLiveSummary,
  periodLabel,
  PLAUSIBLY_LIVE_MS,
  POLL_PRE_GAME_MS,
  POLL_SUMMARY_MS,
  SOON_WINDOW_MS,
  type LiveSummary,
} from '@/lib/espnLive'
import { pct, stamp } from '@/lib/format'
import { gameStatus, type ScoreboardRead } from '@/lib/gameStatus'

/**
 * The scoreboard of a game that is not yet in the published archive, with live
 * statistics once there are any.
 *
 * Score, period, clock, box score and win probability come from ESPN's summary
 * for this one event. The probability is ESPN's own, shown verbatim and
 * labelled; nothing here computes one. A state the feed has not confirmed is
 * said as such: a passed tip-off with no reading is never called upcoming.
 *
 * The cost model, in tick order:
 * - more than ~6h before tip (every offseason visit): no request, ever
 * - inside 6h but before the 30-minute window: sleep until the window
 * - window open, still `pre` (or a poll failed): every 5 minutes, until
 *   the game is four hours past its tip — a postponement stops the loop
 * - `in`: every 45 seconds, paused while the tab is hidden
 * - `post`: one final render, polling over
 */

/** Beyond this before tip, the page does not even arm its timer. */
const ARM_WINDOW_MS = 6 * 3_600_000

export function LiveGame({ gameId, dateUtc, away, home, detail }: {
  gameId: string
  dateUtc: string
  away: ScoreboardSide
  home: ScoreboardSide
  /** Date, time and venue, shown with the state. */
  detail?: string
}) {
  const [summary, setSummary] = useState<LiveSummary | null>(null)
  const [read, setRead] = useState<ScoreboardRead>('loading')
  /** Null until mounted: a static page cannot know the time. */
  const [now, setNow] = useState<number | null>(null)
  // The last box ESPN actually published, with when this page received it.
  // A failed poll keeps it on screen but marks it delayed, never as current.
  const [live, setLive] = useState<{ box: GameBoxScore | null; at: string; delayed: boolean; final: boolean } | null>(null)

  useEffect(() => {
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(timer)
  }, [])

  const tick = useCallback(async (): Promise<number | null> => {
    const started = Date.now()
    const tip = Date.parse(dateUtc)

    if (Number.isFinite(tip)) {
      const untilWindow = tip - SOON_WINDOW_MS - started
      if (untilWindow > 0) {
        // Not yet inside the half-hour window: no request. A reader who
        // keeps the page open is woken exactly when the window opens; a
        // reader browsing a fixture weeks out costs ESPN nothing at all.
        return untilWindow <= ARM_WINDOW_MS ? untilWindow : null
      }
    }

    const next = await fetchLiveSummary(gameId)
    setSummary(next)
    setRead(next ? 'ok' : 'unavailable')
    setNow(Date.now())
    const final = next?.state === 'post' && next.completed
    if (next?.state === 'in' || final) setLive({ box: next!.box, at: new Date().toISOString(), delayed: false, final })
    else if (!next) setLive((previous) => previous && { ...previous, delayed: true })

    if (next?.state === 'in') return POLL_SUMMARY_MS
    if (next?.state === 'post') return null
    // Still `pre`, or the fetch failed. Keep checking slowly while the game
    // could still plausibly start; with no parseable tip there is nothing
    // to bound the loop, so it stops rather than polling forever.
    if (Number.isFinite(tip) && started - tip <= PLAUSIBLY_LIVE_MS) {
      return POLL_PRE_GAME_MS
    }
    return null
  }, [gameId, dateUtc])

  useVisibilityPolling(tick)

  // The cards' Boxscore links target #live-boxscore (live) or
  // #player-box-scores (final); both exist only once the first poll lands.
  const boxShown = !!live
  useEffect(() => {
    const hash = window.location.hash
    if (boxShown && (hash === '#live-boxscore' || hash === '#player-box-scores')) {
      document.getElementById(hash.slice(1))?.scrollIntoView()
    }
  }, [boxShown])

  const tip = Date.parse(dateUtc)
  const row = summary ? {
    id: gameId, state: summary.state, completed: summary.completed, period: summary.period,
    displayClock: summary.displayClock, homeScore: summary.homeScore, awayScore: summary.awayScore, startUtc: dateUtc,
  } : undefined
  const passed = now !== null && tip <= now
  // A feed still calling a game `pre` hours after its time confirms nothing.
  const status = summary?.state === 'pre' && now !== null && now - tip > PLAUSIBLY_LIVE_MS
    ? 'unconfirmed' : gameStatus(row, dateUtc, now, read)
  const scored = status === 'live' || status === 'final'
  const clock = status === 'live' && summary ? [periodLabel(summary.period), summary.displayClock].filter(Boolean).join(' · ') : undefined

  return (
    <>
      <Scoreboard away={away} home={home} status={status} clock={clock} detail={detail}
        score={scored ? { away: summary!.awayScore, home: summary!.homeScore } : null}
        periods={scored ? summary!.periods : null} />

      <div className="mt-2 space-y-1 text-xs leading-relaxed text-[var(--text-secondary)]" data-state-note>
        {status === 'postponed' ? <p>This game was postponed. A new date appears here once the schedule publishes it.</p> : null}
        {status === 'upcoming' && passed ? <p>The listed tip-off time has passed and ESPN has not reported a start.</p> : null}
        {status === 'unconfirmed' ? (
          <p>{live ? `The score feed is not responding. Last update ${stamp(live.at)}.` : 'The current state of this game could not be confirmed.'}</p>
        ) : null}
        {scored && !summary!.periods ? <p>Points by period are not available from ESPN right now.</p> : null}
        {status === 'final' ? <p>Final — the archive page updates with the next data refresh. Saved predictions are compared with the result once it is published there.</p> : null}
        {status === 'live' && summary!.espnHomeWinProbability !== null ? (
          <p>
            <span className="font-semibold text-[var(--accent-info)]">ESPN win probability</span>{' '}
            <span className="numeric text-[var(--text-primary)]">{home.abbreviation} {pct(summary!.espnHomeWinProbability)}</span>{' '}
            — shown as ESPN publishes it, from its own in-game model. The predictions below were made before the game and
            do not update during play.
          </p>
        ) : null}
      </div>

      {live ? <LiveStats live={live} gameDate={dateUtc} /> : null}
    </>
  )
}

function LiveStats({ live, gameDate }: { live: { box: GameBoxScore | null; at: string; delayed: boolean; final: boolean }; gameDate: string }) {
  return (
    <section id="live-boxscore" aria-labelledby="live-boxscore-title" className="mt-4 scroll-mt-20">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="live-boxscore-title" className="text-sm">{live.final ? 'Final boxscore' : 'Live boxscore'}</h2>
        <p className="font-numeric text-[11px] text-[var(--text-tertiary)]" data-live-box-updated>
          {live.delayed ? 'Feed delayed · last updated ' : 'Updated '}{stamp(live.at)}
        </p>
      </div>
      {live.box ? (
        <>
          <TeamTotals box={live.box} />
          <PlayerBoxScores box={live.box} gameDate={gameDate} enableProfiles={false} />
        </>
      ) : <p role="status" className="card p-4 text-xs text-[var(--text-secondary)]">Player stats are unavailable from ESPN right now. They appear here once the feed publishes them.</p>}
    </section>
  )
}
