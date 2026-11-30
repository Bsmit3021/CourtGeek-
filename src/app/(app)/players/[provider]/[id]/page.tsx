import { notFound } from 'next/navigation'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import type { PropObservationProps } from '@/components/players/PropObservation'
import { providerId } from '@/lib/athleteIdentity'
import { getGameForecasts, getLiveRecord } from '@/lib/artifacts'
import { getMatchupView, opponentByAbbreviation, selectOpponent } from '@/lib/courtgeekMatchups'
import {
  getPlayerHistoryView,
  playerHistoryFreshness,
  PLAYER_HISTORY_MAX_WINDOW,
} from '@/lib/courtgeekPlayerHistory'
import { compareHref } from '@/lib/compareParams'
import { selectPlayerProjection } from '@/lib/playerProjection'
import { loadPublicForecast } from '@/lib/publicForecast'
import { HistoryFreshness } from '@/components/players/HistoryFreshness'
import { getIngestionHealth } from '@/lib/ingestion'
import { getPlayerProfile } from '@/lib/playerProfile'
import { getPlayerOdds } from '@/lib/courtgeekPlayerProps'
import { getRosterIndex, rosterIdentity } from '@/lib/courtgeekRosterIndex'
import { getArchivedGame } from '@/lib/history'
import { selectedGameContext } from '@/lib/selectedGame'

export const metadata = { title: 'Player game profile', description: 'A verified ESPN single-game player line, with explicit coverage and source labels.' }

// Game/team search parameters select one known archived result. The existing
// ESPN summary stays force-cached; no career or roster requests are added.
//
// History and estimates are read from PUBLISHED artifacts on disk through the
// same readers every other surface uses — no database and no new request. An
// old `?games=` bookmark still resolves; the page shows one history view.
export default async function PlayerPage({ params, searchParams }: {
  params: Promise<{ provider: string; id: string }>
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const { provider, id } = await params
  if (provider !== 'espn' || !providerId(id)) notFound()
  const query = await searchParams
  const gameId = typeof query.game === 'string' ? providerId(query.game) : null
  const teamId = typeof query.team === 'string' ? providerId(query.team) : null
  const profile = await getPlayerProfile({ provider: 'espn', id }, gameId, teamId)

  const history = getPlayerHistoryView({ provider: 'espn', id }, PLAYER_HISTORY_MAX_WINDOW)
  // Freshness from evidence already deployed beside the artifact: the finals
  // this site has published and its existing ESPN-check health rule. Read
  // per request, so the ingestion clock is measured against now.
  const freshness = history.artifact
    ? playerHistoryFreshness(history.artifact, {
        finals: getLiveRecord()?.games ?? null,
        ingestion: getIngestionHealth(),
      })
    : null
  // `from` is the game a reader came through. Unlike `game`, it needs no box
  // score, so a scheduled or live game can be carried.
  const fromId = typeof query.from === 'string' ? providerId(query.from) : null

  // Oldest first, so the last row of the published window is the latest game.
  const forecasts = getGameForecasts()
  const selectedGame = fromId
    ? selectedGameContext(fromId, getArchivedGame(fromId)?.game ?? null, forecasts?.games.find(g => g.game_id === fromId) ?? null)
    : null
  const latest = history.artifact?.players[`espn:${id}`]?.observations.at(-1) ?? null
  const selection = selectOpponent(query.vs, {
    latest,
    schedule: forecasts?.games ?? null,
    now: new Date(),
  })
  const matchup = {
    selection,
    selectedGame,
    view: getMatchupView({ provider: 'espn', id }, selection.opponent),
    params: Object.entries(query).flatMap(([key, value]) =>
      key === 'vs' || value === undefined ? [] : [value].flat().map(item => [key, item] as const)),
  }

  // The history view reads the published rows and the same opponent file the
  // matchup section already loads.
  const published = history.artifact?.players[`espn:${id}`] ?? null
  const propGames = published ? published.observations.map((o) => ({ gameId: o.game_id, dateUtc: o.date_utc,
    opponent: o.opponent_abbreviation, home: o.home, minutes: o.minutes, pts: o.pts, reb: o.reb, ast: o.ast })) : null
  const view = matchup.view
  const props: PropObservationProps | null = published && propGames ? {
    games: propGames,
    completed: published.completed_observations,
    windowMax: history.artifact!.window_max,
    dnpGames: published.dnp_games,
    opponent: { abbreviation: selection.opponent.abbreviation, name: selection.opponent.name },
    h2h: view.status === 'observed'
      ? view.observations.map((o) => ({ gameId: o.game_id, dateUtc: o.date_utc, opponent: selection.opponent.abbreviation, minutes: o.minutes, pts: o.pts, reb: o.reb, ast: o.ast }))
      : view.status === 'no_recorded_meetings' ? [] : null,
    h2hMeetings: view.status === 'observed' ? view.meetings : undefined,
    odds: getPlayerOdds(id),
    note: freshness ? <HistoryFreshness freshness={freshness} /> : null,
  } : null
  const projection = selectPlayerProjection(loadPublicForecast(), id, new Date())

  const rosterIndex = getRosterIndex()
  // The comparison page accepts exactly the published catalog.
  const compare = published || rosterIndex?.players.some((p) => p.id === id) ? compareHref({ a: id, b: null }) : null

  return <PlayerProfileView compare={compare} props={props} profile={profile} roster={rosterIdentity(rosterIndex, id, new Date())} history={history} projection={projection} matchup={matchup} />
}
