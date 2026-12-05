'use client'

import { useEffect, useState } from 'react'
import { getEspnInjuries, type InjuryReportData } from '@/lib/espn'
import { fetchLiveScoreboard, type LiveScore } from '@/lib/espnLive'
import { opponentByAbbreviation } from '@/lib/matchupOpponents'
import type { PublicGame } from '@/lib/betaForecastSchema'

type Availability = { key: string; checked: boolean; report: InjuryReportData | null; scores: LiveScore[] | null; unavailable: boolean }
const initial = (key: string): Availability => ({ key, checked: false, report: null, scores: null, unavailable: false })
const REFRESH_MS = 5 * 60_000

/** Browser-only, one league injury report and scoreboard per refresh; never rewrites a forecast. */
export function useProjectionAvailability(games: PublicGame[]) {
  const names = [...new Set(games.flatMap(g => [g.home, g.away]).flatMap(code => {
    const team = opponentByAbbreviation(code)
    return team ? [team.name] : []
  }))].sort()
  const key = names.length ? games.map(g => g.game_id + ':' + g.tipoff_utc).sort().join(',') : ''
  const [state, setState] = useState<Availability>(() => initial(''))
  useEffect(() => {
    if (!key) return
    let active = true, busy = false
    const refresh = async () => {
      if (!active || busy || document.visibilityState === 'hidden') return
      busy = true
      try {
        const [report, scores] = await Promise.all([
          getEspnInjuries(names, true).catch(() => null),
          fetchLiveScoreboard().catch(() => null),
        ])
        if (!active) return
        setState(previous => ({
          key, checked: true,
          report: report?.status === 'available' ? report : previous.key === key ? previous.report : null,
          scores: scores ?? (previous.key === key ? previous.scores : null),
          unavailable: report?.status !== 'available' || scores === null,
        }))
      } finally { busy = false }
    }
    void refresh()
    const timer = setInterval(() => void refresh(), REFRESH_MS)
    const visible = () => { if (document.visibilityState !== 'hidden') void refresh() }
    document.addEventListener('visibilitychange', visible)
    window.addEventListener('focus', visible)
    return () => { active = false; clearInterval(timer); document.removeEventListener('visibilitychange', visible); window.removeEventListener('focus', visible) }
    // The sorted game key determines the teams and day; do not restart on each clock tick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return key ? (state.key === key ? state : initial(key)) : { ...initial(''), checked: true }
}
