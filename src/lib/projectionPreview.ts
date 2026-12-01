/**
 * Which published player estimates Today previews: the highest projected points
 * among games still ahead. A selection only — every figure is the artifact's own,
 * and a player without a published points estimate is never listed.
 */
import { easternDay } from './courtside'
import { PREGAME, type PublicForecast, type PublicGame, type PublicPlayer } from './betaForecastSchema'

export const PREVIEW_LIMIT = 6

export interface PreviewRow { player: PublicPlayer; game: PublicGame }

/** Highest points first; ties by name, as on Predictions. */
const ranked = (rows: PreviewRow[]) => rows
  .filter(({ player }) => player.stats.pts.value !== null)
  .sort((a, b) => b.player.stats.pts.value! - a.player.stats.pts.value! || a.player.name.localeCompare(b.player.name))

/**
 * Pre-game issues only, each game cut to its own leading players, so the page
 * carries a handful of rows and the browser can still drop games that start.
 */
export function previewGames(forecast: PublicForecast): PublicGame[] {
  return forecast.games
    .filter((game) => game.timing.mode === PREGAME)
    .map((game) => ({ ...game, players: ranked(game.players.map((player) => ({ player, game }))).slice(0, PREVIEW_LIMIT).map((r) => r.player) }))
    .filter((game) => game.players.length > 0)
}

/** The published games on one Eastern date; every game when no date is given. */
export const gamesOn = (games: PublicGame[], day?: string) =>
  day ? games.filter((game) => easternDay(game.tipoff_utc) === day) : games

/**
 * Games still ahead only. `now` is null until the page has mounted: with no
 * clock, nothing can be called upcoming, so nothing is listed.
 */
export function previewRows(games: PublicGame[], now: number | null, day?: string): PreviewRow[] {
  if (now === null) return []
  return ranked(gamesOn(games, day)
    .filter((game) => Date.parse(game.tipoff_utc) > now)
    .flatMap((game) => game.players.map((player) => ({ player, game })))).slice(0, PREVIEW_LIMIT)
}
