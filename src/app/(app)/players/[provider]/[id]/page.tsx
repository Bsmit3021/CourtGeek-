import { notFound } from 'next/navigation'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import { providerId } from '@/lib/athleteIdentity'
import {
  getPlayerHistoryView,
  playerHistoryWindow,
} from '@/lib/courtgeekPlayerHistory'
import { getPlayerProfile } from '@/lib/playerProfile'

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
  // The window links keep whichever game context the reader arrived with.
  const context = new URLSearchParams()
  if (gameId) context.set('game', gameId)
  if (teamId) context.set('team', teamId)
  const suffix = context.toString()
  const basePath = `/players/espn/${id}${suffix ? `?${suffix}` : ''}`

  return <PlayerProfileView profile={profile} history={history} basePath={basePath} />
}
