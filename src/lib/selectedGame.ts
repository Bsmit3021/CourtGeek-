/** The game a reader came through on the way to a player. Pure. */

export interface SelectedGame {
  id: string
  /** `final` only when the results archive holds it. */
  status: 'final' | 'not_final'
  label: string
  teams: [string, string]
}

export function selectedGameContext(
  id: string,
  archived: { away: string; home: string } | null,
  upcoming: { away: { abbreviation: string }; home: { abbreviation: string } } | null,
): SelectedGame | null {
  const [away, home, status] = archived
    ? [archived.away, archived.home, 'final' as const]
    : upcoming
      ? [upcoming.away.abbreviation, upcoming.home.abbreviation, 'not_final' as const]
      : [null, null, null]
  if (!away || !home || !status) return null
  return { id, status, label: `${away} at ${home}`, teams: [away, home] }
}

/** Back to the game, reopening the player's roster: the side facing `opponent`. */
export function selectedGameHref(game: SelectedGame, opponent?: string): string {
  const team = game.teams.includes(opponent ?? '') ? game.teams.find(t => t !== opponent) : null
  return `/games/${game.id}#${team ? `roster-${team}` : 'team-rosters'}`
}
