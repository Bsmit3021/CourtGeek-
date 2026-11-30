import { ProbabilityBar } from '@/components/forecast/ProbabilityBar'
import { LiveGame } from '@/components/game/LiveGame'
import { BackLink } from '@/components/primitives/BackLink'
import type { GameForecast } from '@/lib/artifacts'
import { easternDay } from '@/lib/courtside'
import { dayLabel, gameTime, stamp } from '@/lib/format'
import { MatchupSections } from './MatchupSections'

/**
 * The top of a game that is not yet archived: the scoreboard, which follows the
 * game's state in the browser, and the timing of the published game forecast.
 */
export function MatchupHeader({ game, generatedAt, trainedThrough, records }: {
  game: GameForecast
  generatedAt: string
  trainedThrough?: string | null
  records: { home?: string; away?: string }
}) {
  const day = easternDay(game.date_utc)
  const side = (team: GameForecast['home'], record?: string) => ({
    abbreviation: team.abbreviation, name: team.name, logo: team.logo,
    href: `/teams/${team.abbreviation}`, record: record ?? 'Record unavailable',
  })
  const pregame = Date.parse(generatedAt) < Date.parse(game.date_utc)
  return <header className="mb-4">
    <BackLink href={`/games?date=${day}`} label="Daily slate" className="inline-flex min-h-[44px] items-center gap-2 text-xs text-[var(--accent-info)] hover:underline" />
    <h1 className="mb-2 text-lg leading-snug sm:text-2xl">{game.away.name} <span className="text-[var(--text-tertiary)]">at</span> {game.home.name}</h1>
    <LiveGame gameId={game.game_id} dateUtc={game.date_utc} away={side(game.away, records.away)} home={side(game.home, records.home)}
      detail={`${dayLabel(day)} · ${gameTime(game.date_utc)}`} />
    <p className="mt-2 text-xs text-[var(--text-secondary)]">{game.venue ?? 'Venue unavailable'}{game.neutral_site ? ' · neutral venue' : ''}</p>
    {pregame ? <details className="mt-2 border-t border-[var(--border-color)]">
      <summary className="min-h-[44px] cursor-pointer py-3 text-xs text-[var(--accent-info)]">Win chances &amp; forecast timing</summary>
      <p className="eyebrow mb-3 pt-2">Published pre-game win probability</p>
      <ProbabilityBar homeLabel={game.home.abbreviation} awayLabel={game.away.abbreviation} pHome={game.p_home} />
      <dl className="mt-4 grid gap-3 border-t border-[var(--border-color)] pt-4 text-xs sm:grid-cols-2">
        <div><dt className="text-[var(--text-tertiary)]">Forecast published</dt><dd className="mt-1 font-numeric">{stamp(generatedAt)}</dd></div>
        <div><dt className="text-[var(--text-tertiary)]">Results used through</dt><dd className="mt-1 font-numeric">{stamp(trainedThrough ?? undefined)}</dd></div>
      </dl>
      <p className="mt-3 text-xs leading-relaxed text-[var(--text-secondary)]">Pre-game snapshot; injuries and roster changes are not inputs to these probabilities.</p>
    </details> : null}
    <MatchupSections />
  </header>
}
