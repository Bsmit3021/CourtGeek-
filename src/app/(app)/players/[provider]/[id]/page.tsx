import { notFound } from 'next/navigation'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import type { PropObservationProps } from '@/components/players/PropObservation'
import { providerId } from '@/lib/athleteIdentity'
import { getGameForecasts, getLiveRecord } from '@/lib/artifacts'
import { getMatchupView, opponentByAbbreviation, selectOpponent } from '@/lib/courtgeekMatchups'
import {
  getPlayerHistoryView,
  playerHistoryFreshness,
  playerHistoryWindow,
} from '@/lib/courtgeekPlayerHistory'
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
// `games` selects the observed-history window (L3/L5/L10), read from the
// PUBLISHED artifact on disk through the same reader pattern every other
// surface uses — no database, no new request, no statistic computed here.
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

  const window = playerHistoryWindow(query.games)
  const history = getPlayerHistoryView({ provider: 'espn', id }, window)
  // Freshness from evidence already deployed beside the artifact: the finals
  // this site has published and its existing ESPN-check health rule. Read
  // per request, so the ingestion clock is measured against now.
  const freshness = history.artifact
    ? playerHistoryFreshness(history.artifact, {
        finals: getLiveRecord()?.games ?? null,
        ingestion: getIngestionHealth(),
      })
    : null
  // The window links keep whichever game context the reader arrived with.
  const context = new URLSearchParams()
  if (gameId) context.set('game', gameId)
  if (teamId) context.set('team', teamId)
  // An explicit opponent survives an L3/L5/L10 change.
  const asked = opponentByAbbreviation(query.vs)
  if (asked) context.set('vs', asked.abbreviation)
  // `from` is the game a reader came through. Unlike `game`, it needs no box
  // score, so a scheduled or live game can be carried.
  const fromId = typeof query.from === 'string' ? providerId(query.from) : null
  if (fromId) context.set('from', fromId)
  const suffix = context.toString()
  const basePath = `/players/espn/${id}${suffix ? `?${suffix}` : ''}`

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

  // Prop observations read the full published season record (not the L3/L5/L10
  // view window) and the same opponent file the matchup section already loads.
  const published = history.artifact?.players[`espn:${id}`] ?? null
  const propGames = published ? published.observations.map((o) => ({ gameId: o.game_id, dateUtc: o.date_utc,
    opponent: o.opponent_abbreviation, minutes: o.minutes, pts: o.pts, reb: o.reb, ast: o.ast })) : null
  const view = matchup.view
  const props: PropObservationProps | null = published && propGames ? {
    games: propGames,
    dnpGames: published.dnp_games,
    opponent: { abbreviation: selection.opponent.abbreviation, name: selection.opponent.name },
    h2h: view.status === 'observed'
      ? view.observations.map((o) => ({ gameId: o.game_id, dateUtc: o.date_utc, opponent: selection.opponent.abbreviation, minutes: o.minutes, pts: o.pts, reb: o.reb, ast: o.ast }))
      : view.status === 'no_recorded_meetings' ? [] : null,
    h2hMeetings: view.status === 'observed' ? view.meetings : undefined,
    odds: getPlayerOdds(id),
  } : null

  return <PlayerProfileView props={props} profile={profile} roster={rosterIdentity(getRosterIndex(), id, new Date())} history={history} freshness={freshness} basePath={basePath} matchup={matchup} />
}
