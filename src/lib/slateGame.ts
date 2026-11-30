/**
 * What a schedule card or calendar chip needs from a forecast, and nothing else.
 * These pages hand their games to the browser, so every other field would be
 * downloaded and parsed for no one.
 */

// Types only: the artifact readers reach node:fs.
import type { GameForecast, GameSide } from './artifacts'

export type SlateSide = Pick<GameSide, 'abbreviation' | 'name' | 'logo'>

export type SlateGame = Pick<GameForecast, 'game_id' | 'date_utc' | 'p_home' | 'p_away'> & {
  home: SlateSide
  away: SlateSide
}

/**
 * One object per team: React sends a repeated object once and refers to it
 * afterwards, so a season of games carries each name and logo a single time.
 */
export function toSlateGames(games: ReadonlyArray<GameForecast>): SlateGame[] {
  const sides = new Map<string, SlateSide>()
  const side = ({ abbreviation, name, logo }: GameSide): SlateSide => {
    const key = JSON.stringify([abbreviation, name, logo])
    let known = sides.get(key)
    if (!known) sides.set(key, known = { abbreviation, name, logo })
    return known
  }
  return games.map((g) => ({
    game_id: g.game_id, date_utc: g.date_utc, p_home: g.p_home, p_away: g.p_away,
    home: side(g.home), away: side(g.away),
  }))
}
