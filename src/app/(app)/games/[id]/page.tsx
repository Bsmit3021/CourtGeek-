import Link from 'next/link'
import { notFound } from 'next/navigation'

import { PlayerBoxScores } from '@/components/players/PlayerBoxScores'
import { TeamRosters } from '@/components/players/TeamRosters'
import { WinProbabilityChart } from '@/components/charts/WinProbabilityChart'
import { GameProjections } from '@/components/game/GameProjections'
import { PredictionTiming } from '@/components/game/PredictionTiming'
import { SavedPrediction } from '@/components/game/SavedPrediction'
import { Scoreboard } from '@/components/game/Scoreboard'
import { TeamTotals } from '@/components/game/TeamTotals'
import { BackLink } from '@/components/primitives/BackLink'
import { StatTile } from '@/components/primitives/StatTile'
import { MatchupHeader } from '@/components/schedule/MatchupHeader'
import { MatchupSections } from '@/components/schedule/MatchupSections'
import { GameOutlook } from '@/components/forecast/GameOutlook'
import { InjuryReport } from '@/components/schedule/InjuryReport'
import { ShootingContextSection } from '@/components/scouting/ShootingContextSection'
import { getGameForecasts, getLiveRecord } from '@/lib/artifacts'
import { getPlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import { savedOutcome, savedPlayerComparison, type PlayerComparisonView, type SavedOutcome } from '@/lib/gameComparison'
import type { PublicGame } from '@/lib/betaForecastSchema'
import { loadPublicForecast } from '@/lib/publicForecast'
import { getSavedPlayerForecast } from '@/lib/savedForecast'
import {
  getEspnBoxScore,
  getEspnInjuries,
  getEspnWinProbability,
  type GameBoxScore,
  type InjuryReportData,
  type WinProbability,
} from '@/lib/espn'
import { moneyline, num, pct, signed, spread } from '@/lib/format'
import {
  SEASON_TYPE_LABEL,
  formFor,
  getAllStarEvent,
  getArchivedGame,
  getGameContext,
  getMatchups,
  meetingsBetween,
  teamMetaFromStandings,
  type AllStarEvent,
  type ArchiveGame,
  type Meeting,
  type SeasonFile,
} from '@/lib/history'
import { cn } from '@/lib/utils'

export const dynamic = 'force-static'
// 31,844 archived games is far too many to prerender, and prerendering only
// some would 404 the rest. The route renders on demand and caches.
export const dynamicParams = true
// Cached UNTIL THE NEXT DEPLOY, not on a timer. The revalidate used to be a
// day, and that was a billing bug, not a freshness feature — the same bug
// the NFL sibling found and fixed: an archived game never changes between
// deploys, but every crawler visit after expiry re-rendered and re-cached
// the page (an ISR write) across ~31k archive URLs, every day, which is how
// a free Vercel team burns its 200k-write allowance on a site with no
// traffic. The forecast deploy already resets this cache several times a
// day, which is exactly the cadence the underlying artifacts change at.
// The ESPN fetches inside are pinned to matching cache modes in lib/espn.ts
// so no fetch drags the route back onto a timer.
export const revalidate = false

export function generateStaticParams() {
  // Prerender only the upcoming slate — the pages anyone is actually
  // browsing before the season starts. Everything else renders on request.
  const forecasts = getGameForecasts()
  return (forecasts?.games ?? []).slice(0, 60).map((g) => ({ id: g.game_id }))
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ id: string }>
}) {
  const { id } = await params
  const archived = getArchivedGame(id)
  if (archived) {
    const { game } = archived
    return {
      title: `${game.away} ${game.away_score} – ${game.home_score} ${game.home}`,
    }
  }
  const forecasts = getGameForecasts()
  const upcoming = forecasts?.games.find((g) => g.game_id === id)
  if (upcoming) {
    return { title: `${upcoming.away.abbreviation} at ${upcoming.home.abbreviation}` }
  }
  return { title: 'Game' }
}

export default async function GamePage({
  params,
}: {
  params: Promise<{ id: string }>
}) {
  const { id } = await params

  const archived = getArchivedGame(id)
  if (archived) {
    // Only played games have player lines or a win-probability curve, so
    // the network calls are scoped to the branch that can use them — an
    // upcoming fixture would spend two requests to learn nobody has played
    // yet. Both read the same ESPN summary document and Next dedupes them
    // into one request within the render pass.
    const [box, winProbability] = await Promise.all([
      getEspnBoxScore(id),
      getEspnWinProbability(id),
    ])
    return (
      <PlayedGame
        game={archived.game}
        standings={archived.season.standings}
        seasonFile={archived.season}
        box={box}
        winProbability={winProbability}
        outcome={savedOutcome(archived.game, getLiveRecord())}
        players={savedPlayerComparison(archived.game, getSavedPlayerForecast(id), getPlayerHistoryArtifact(), box)}
      />
    )
  }

  // All-Star games are not in the season archive: their sides carry no
  // conference, so every franchise filter in the pipeline drops them. They
  // are published separately and looked up here.
  const allStar = getAllStarEvent(id)
  if (allStar) {
    const box = await getEspnBoxScore(id)
    return <AllStarGame event={allStar} box={box} />
  }

  const forecasts = getGameForecasts()
  const upcoming = forecasts?.games.find((g) => g.game_id === id)
  if (upcoming && forecasts) {
    // Availability, for the branch where it can still change the game. On an
    // archived fixture it would be today's report about a game played years
    // ago, which is worse than nothing.
    // Full display names: ESPN's injuries endpoint publishes `displayName`
    // and no abbreviation, so an abbreviation here matches nothing.
    const injuries = await getEspnInjuries([
      upcoming.home.name,
      upcoming.away.name,
    ])
    // The published view, or the saved snapshot once the view has dropped the
    // game. Neither is ever recalculated.
    const published = loadPublicForecast()
    const projected = (published.status === 'ok' ? published.forecast.games.find((g) => g.game_id === id) : undefined)
      ?? getSavedPlayerForecast(id)?.game ?? null
    return <UpcomingGame game={upcoming} injuries={injuries}
      projected={projected} projectionsPublished={published.status === 'ok'}
      gameSeason={forecasts.season}
      generatedAt={forecasts.generated_at} trainedThrough={forecasts.trained_through} />
  }

  notFound()
}

/* -------------------------------------------------------------- all-star */

/**
 * An All-Star game: the result, the periods and the box score — and no
 * forecast, because there is not one and inventing one would be a category
 * error rather than a feature.
 */
function AllStarGame({
  event,
  box,
}: {
  event: AllStarEvent
  box: GameBoxScore | null
}) {
  const side = (team: AllStarEvent['home']) => ({
    abbreviation: team.abbreviation ?? team.name, name: team.name, logo: team.logo,
  })
  return (
    <div>
      <header className="mb-4">
        <BackLink href="/games" label="Games" />
        <p className="eyebrow mt-3">
          {event.label} · {event.season - 1}-{String(event.season).slice(2)}
        </p>
        <h1 className="mb-2 mt-1 text-lg leading-snug sm:text-2xl">{event.away.name} at {event.home.name}</h1>
        <Scoreboard away={side(event.away)} home={side(event.home)} status="final"
          score={{ away: event.away_score, home: event.home_score }}
          periods={event.q_away && event.q_home ? { away: event.q_away, home: event.q_home } : null} />
        <p className="mt-2 text-xs text-[var(--text-tertiary)]">
          {new Date(event.date).toLocaleString('en-US', {
            weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
            timeZone: 'America/New_York',
          })}
          {event.venue ? ` · ${event.venue}` : ''}
        </p>
      </header>

      {event.q_home && event.q_away ? null : (
        <section className="card mb-6 p-4">
          <h2 className="text-sm">No period breakdown</h2>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Since 2024 the All-Star Game has been an untimed race to a target
            score, so the source publishes no period scores — absent, not four
            zeros.
          </p>
        </section>
      )}

      <section className="card mb-6 p-4">
        <h2 className="text-sm">No forecast</h2>
        <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          Deliberately: these sides exist for one night, and a rating fitted
          on 82-game franchises has nothing to say about them (source label{' '}
          <code className="font-numeric">{event.phase}</code>).
        </p>
      </section>

      {box ? (
        <PlayerBoxScores box={box} gameDate={event.date} enableProfiles={false} />
      ) : (
        <section id="player-box-scores" className="card scroll-mt-20 p-4">
          <h2 className="text-sm">No player box score</h2>
          <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
            Player lines are read from ESPN when this page is built, and the
            request did not come back.
          </p>
        </section>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- played */

function PlayedGame({
  game,
  standings,
  seasonFile,
  box,
  winProbability,
  outcome,
  players,
}: {
  game: ArchiveGame
  standings: Parameters<typeof teamMetaFromStandings>[0]
  seasonFile: SeasonFile
  box: GameBoxScore | null
  winProbability?: WinProbability | null
  outcome: SavedOutcome
  players: PlayerComparisonView | null
}) {
  const teams = teamMetaFromStandings(standings)
  const homeWon = game.home_score > game.away_score
  const margin = Math.abs(game.home_score - game.away_score)
  // The head-to-head surface knows current franchises only, so an archived
  // game between, say, the SuperSonics and the Nets gets no link into it.
  const current = new Set((getMatchups()?.teams ?? []).map((t) => t.abbreviation))
  const priceable = current.has(game.home) && current.has(game.away)
  const side = (code: string) => ({
    abbreviation: code, name: teams[code]?.name ?? code, logo: teams[code]?.logo,
    href: current.has(code) ? `/teams/${code}` : null,
  })
  const periods = periodsOf(game)

  return (
    <div>
      <header className="mb-4">
        <BackLink href="/games" label="Games" />
        <p className="eyebrow mt-3">
          {[SEASON_TYPE_LABEL[game.type], game.phase, game.ot > 0 ? (game.ot === 1 ? 'OT' : `${game.ot}OT`) : null].filter(Boolean).join(' · ')}
        </p>
        <h1 className="mb-2 mt-1 text-lg leading-snug sm:text-2xl">
          {side(game.away).name} <span className="text-[var(--text-tertiary)]">at</span> {side(game.home).name}
        </h1>
        <Scoreboard away={side(game.away)} home={side(game.home)} status="final" running
          score={{ away: game.away_score, home: game.home_score }} periods={periods} />
        <p className="mt-2 text-xs text-[var(--text-tertiary)]">
          {new Date(game.date).toLocaleString('en-US', {
            weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
            timeZone: 'America/New_York',
          })}
          {game.venue ? ` · ${game.venue}` : ''}
          {game.neutral ? ' · neutral court' : ''}
        </p>
        {!periods ? (
          <p className="mt-1 text-xs text-[var(--text-tertiary)]" data-no-periods>
            The source published no usable quarter scores for this game — shown as absent, not as four zeros.
          </p>
        ) : game.ot > 0 ? (
          <p className="mt-1 text-[11px] text-[var(--text-tertiary)]">
            The OT column is the balance between regulation and the final score — the source publishes period totals, not each overtime separately.
          </p>
        ) : null}
        <MatchupSections mode="played" />
      </header>

      <SavedPrediction outcome={outcome} players={players}
        game={{ id: game.id, date: game.date, home: game.home, away: game.away }} />

      {/* The curve goes directly beneath the running score it explains: the
          quarters say who won the third, and this says when it stopped being
          in doubt. */}
      {winProbability ? (
        <section className="card mb-6 p-4">
          <h2 className="mb-3 text-sm">How it swung</h2>
          <WinProbabilityChart
            probability={winProbability}
            homeLabel={game.home}
            awayLabel={game.away}
          />
        </section>
      ) : null}

      <details id="recorded-forecast" className="card mb-4 scroll-mt-20 p-4">
        <summary className="min-h-[44px] cursor-pointer py-1 text-sm text-[var(--text-secondary)]">After-the-game reconstruction <span className="ml-2 text-[10px] text-[var(--accent-warn)]">{game.p_model !== undefined ? 'Backtest' : 'No forecast'}</span></summary>
        <p className="mb-3 text-xs leading-relaxed text-[var(--text-secondary)]" data-reconstruction-note>
          Calculated after the game by replaying the model on earlier data. It is not a pre-game prediction and was not
          saved before tip-off; the saved prediction, where there is one, is shown above.
        </p>
      {game.p_model !== undefined ? (
        <RecordedForecast
          game={game}
          homeWon={homeWon}
          margin={margin}
          priceable={priceable}
        />
      ) : (
        <section className="card mb-6 p-4">
          <h2 className="text-sm">No forecast for this game</h2>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            It falls inside the warm-up seasons the model was fitted on —
            reconstructing a forecast now would be a model that had seen the
            answer.
          </p>
        </section>
      )}

      </details>

      <details className="card mb-4 p-4">
        <summary className="min-h-[44px] cursor-pointer text-sm text-[var(--text-secondary)]">Team trends &amp; shooting</summary>
      <ShootingContextSection gameDate={game.date} gameSeason={game.season} gameId={game.id} seasonFile={seasonFile}
        teams={[{ id: game.away_id, abbreviation: game.away, name: teams[game.away]?.name ?? game.away },
          { id: game.home_id, abbreviation: game.home, name: teams[game.home]?.name ?? game.home }]} />

      </details>

      <TeamRosters gameId={game.id} gameFinal awayAbbreviation={game.away} homeAbbreviation={game.home} />

      {box ? (
        <>
          <div id="game-stats" className="scroll-mt-20"><TeamTotals box={box} /></div>
          <PlayerBoxScores box={box} gameDate={game.date} />
        </>
      ) : (
        <>
          <section id="player-box-scores" className="card mb-6 scroll-mt-20 p-4">
            <h2 className="text-sm">No player box score</h2>
            <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
              Player lines are read from ESPN when this page is built and the
              request did not come back — the result, periods and forecast
              above are unaffected.
            </p>
          </section>
          <div id="game-stats" className="mb-6 scroll-mt-20">
            {game.box_home && game.box_away ? <BoxScore game={game} /> : (
              <p className="card p-4 text-xs text-[var(--text-secondary)]">No team statistics are published for this game.</p>
            )}
          </div>
        </>
      )}

      <SeriesHistory away={game.away} home={game.home} excludeId={game.id} />
    </div>
  )
}

/**
 * What the model said, and what happened.
 *
 * The probability it gave the outcome that ACTUALLY happened leads, with
 * Brier beside it — "it gave this 16%" is what a person can reason about,
 * where a bare Brier is not.
 *
 * **The one-game caveat prints on a hit as well as a miss.** A hit read as
 * proof is the same error in the flattering direction.
 */
function RecordedForecast({
  game,
  homeWon,
  margin,
  priceable,
}: {
  game: ArchiveGame
  homeWon: boolean
  margin: number
  /** Both sides exist in the current matchup grid, so /predict can take them. */
  priceable: boolean
}) {
  const pModel = game.p_model!
  const gaveOutcome = homeWon ? pModel : 1 - pModel
  const brier = (pModel - (homeWon ? 1 : 0)) ** 2
  const marketGave =
    game.p_market !== undefined
      ? homeWon
        ? game.p_market
        : 1 - game.p_market
      : null

  return (
    <section className="card mb-6 p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm">Reconstructed estimate</h2>
        <span className="font-numeric text-[10px] uppercase tracking-[0.12em] text-[var(--accent-warn)]">
          Backtest
        </span>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <div>
          <p className="eyebrow">It gave the winner</p>
          <p
            className={cn(
              'numeric mt-1 text-2xl',
              gaveOutcome >= 0.5
                ? 'text-[var(--accent-primary)]'
                : 'text-[var(--accent-loss)]',
            )}
          >
            {pct(gaveOutcome, 1)}
          </p>
        </div>
        <div>
          <p className="eyebrow" title="Brier score: the average squared error of the win chance; lower is better">Error score</p>
          <p className="numeric mt-1 text-2xl text-[var(--text-primary)]">
            {num(brier, 4)}
          </p>
        </div>
        <div>
          <p className="eyebrow">The market gave it</p>
          <p className="numeric mt-1 text-2xl text-[var(--text-secondary)]">
            {marketGave !== null ? pct(marketGave, 1) : '—'}
          </p>
        </div>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-[var(--border-color)] pt-3 sm:grid-cols-4">
        <StatTile dl label="Proj. margin">{signed(game.exp_margin ?? 0)}</StatTile>
        <StatTile dl label="Actual margin">
          {`${homeWon ? '+' : '-'}${margin}`}
        </StatTile>
        <StatTile dl label="Proj. total">{num(game.exp_total, 1)}</StatTile>
        <StatTile dl label="Actual total">
          {String(game.home_score + game.away_score)}
        </StatTile>
        <StatTile dl label="Strength rating, away">{num(game.elo_away, 0)}</StatTile>
        <StatTile dl label="Strength rating, home">{num(game.elo_home, 0)}</StatTile>
        <StatTile dl label="Spread">{spread(game.spread_home ?? null)}</StatTile>
        <StatTile dl label="Moneyline">
          {game.ml_away !== undefined && game.ml_home !== undefined
            ? `${moneyline(game.ml_away)} / ${moneyline(game.ml_home)}`
            : '—'}
        </StatTile>
      </dl>

      <p className="mt-4 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        <strong className="text-[var(--text-secondary)]">
          A reconstruction, not a published call
        </strong>{' '}
        — the model never saw the result, but nobody read this number before
        tip-off either, and one game is no evidence either way.
      </p>
      {priceable ? <PredictLinks home={game.home} away={game.away} /> : null}
    </section>
  )
}

/** Warehouse box columns, used only when ESPN cannot be reached. */
const BOX_ROWS: Array<[string, string]> = [
  ['fgm', 'FG made'], ['fga', 'FG att'], ['fg3m', '3P made'], ['fg3a', '3P att'],
  ['ftm', 'FT made'], ['fta', 'FT att'], ['reb', 'Rebounds'],
  ['oreb', 'Off. reb'], ['ast', 'Assists'], ['stl', 'Steals'],
  ['blk', 'Blocks'], ['tov', 'Turnovers'], ['pf', 'Fouls'],
]

function BoxScore({ game }: { game: ArchiveGame }) {
  const home = game.box_home!
  const away = game.box_away!
  const rows = BOX_ROWS.filter(([key]) => key in home || key in away)
  if (!rows.length) return null

  return (
    <section>
      <h2 className="mb-3 text-sm">Team box score</h2>
      <div className="card overflow-x-auto" tabIndex={0} role="region" aria-label="Stored team box score">
        <table>
          <thead>
            <tr>
              <th scope="col">Stat</th>
              <th scope="col" className="numeric text-right">{game.away}</th>
              <th scope="col" className="numeric text-right">{game.home}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([key, label]) => (
              <tr key={key}>
                <td className="text-[var(--text-secondary)]">{label}</td>
                <td className="numeric text-right">
                  {away[key] !== undefined ? num(away[key], 0) : '—'}
                </td>
                <td className="numeric text-right">
                  {home[key] !== undefined ? num(home[key], 0) : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
        From the stored warehouse columns, which the scoreboard fills only
        partly — the complete set arrives from ESPN when that request
        succeeds.
      </p>
    </section>
  )
}

/* -------------------------------------------------------------- upcoming */

function UpcomingGame({
  game,
  gameSeason,
  injuries,
  generatedAt,
  trainedThrough,
  projected,
  projectionsPublished,
}: {
  game: NonNullable<ReturnType<typeof getGameForecasts>>['games'][number]
  projected: PublicGame | null
  projectionsPublished: boolean
  gameSeason: number
  injuries: InjuryReportData
  generatedAt: string
  trainedThrough?: string | null
}) {
  return (
    <div>
      <MatchupHeader game={game} generatedAt={generatedAt} trainedThrough={trainedThrough}
        records={{ home: recordLine(game.home.abbreviation), away: recordLine(game.away.abbreviation) }} />

      {/* A forecast made after its game began is not a pre-game prediction. */}
      {Date.parse(generatedAt) < Date.parse(game.date_utc) ? (
        <>
          <div className="mb-1"><PredictionTiming label="Game prediction issued" issuedAt={generatedAt} tipoff={game.date_utc} /></div>
          <GameOutlook game={game}>
            <PredictLinks home={game.home.abbreviation} away={game.away.abbreviation} />
          </GameOutlook>
        </>
      ) : (
        <section id="forecast" className="card mb-4 scroll-mt-20 p-4">
          <h2 className="text-sm">No pre-game prediction shown</h2>
          <p className="mt-2 text-xs text-[var(--text-secondary)]">The current publication was made after this game&apos;s tip-off time, so it is not presented as a pre-game prediction.</p>
        </section>
      )}

      <GameProjections projected={projected} published={projectionsPublished} tipoff={game.date_utc}
        teams={[game.away, game.home].map((t) => ({ abbreviation: t.abbreviation, name: t.name }))} />

      <TeamRosters gameId={game.game_id} awayAbbreviation={game.away.abbreviation} homeAbbreviation={game.home.abbreviation} />

      <div id="availability" className="scroll-mt-20"><InjuryReport
        injuries={injuries}
        away={game.away}
        home={game.home}
      /></div>

      <details id="market" className="card mb-4 scroll-mt-20 p-4">
        <summary className="min-h-[44px] cursor-pointer py-1 text-sm text-[var(--text-primary)]">Odds &amp; comparison</summary>

      {game.value ? (
        <section className="mt-3">
          <h2 className="mb-1 text-sm">Betting market comparison</h2>
          <p className="mb-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">For research only. This is not betting advice, and it does not recommend any wager.</p>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatTile dl label="Moneyline">
              {`${moneyline(game.value.ml_away)} / ${moneyline(game.value.ml_home)}`}
            </StatTile>
            <StatTile dl label="Market chance, home">{pct(game.value.fair_home)}</StatTile>
            <StatTile dl label="Model minus market">{signed(game.value.edge * 100, 2)} pts</StatTile>
          </dl>
        </section>
      ) : (
        <section className="mt-3">
          <h2 className="text-sm">No market line</h2>
          <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
            No sportsbook has published a price for this game yet, so there is
            nothing to compare the forecast against.
          </p>
        </section>
      )}

      </details>

      <details className="card mb-4 p-4">
        <summary className="min-h-[44px] cursor-pointer py-1 text-sm text-[var(--text-primary)]">Team trends &amp; shooting</summary>
        <div className="mt-3"><ShootingContextSection gameDate={game.date_utc} gameSeason={gameSeason} gameId={game.game_id}
          teams={[{ id: game.away.team_id, abbreviation: game.away.abbreviation, name: game.away.name },
            { id: game.home.team_id, abbreviation: game.home.abbreviation, name: game.home.name }]} /></div>
      </details>

      <details id="context" className="card mb-4 scroll-mt-20 p-4">
        <summary className="min-h-[44px] cursor-pointer py-1 text-sm text-[var(--text-primary)]">Recent meetings &amp; form</summary>
      <div className="mt-3"><SeriesHistory
        away={game.away.abbreviation}
        home={game.home.abbreviation}
      /></div>

      <div className="mb-6 grid gap-4 md:grid-cols-2">
        <FormPanel abbreviation={game.away.abbreviation} name={game.away.name} />
        <FormPanel abbreviation={game.home.abbreviation} name={game.home.name} />
      </div>
      </details>
    </div>
  )
}

/* -------------------------------------------------------------- context */

/**
 * When these two last met, and what happened.
 *
 * The first thing anybody looking up a fixture wants, and the thing a
 * probability on its own cannot give them. Every row is a link into the
 * full game page, so the history is browsable rather than decorative.
 *
 * **Absent history is stated, not hidden.** Two clubs with no meeting in the
 * corpus is a real fact — an expansion side, a relocation, a gap in the
 * ingest — and an empty section that silently disappears looks the same as
 * one that failed to load.
 */
function SeriesHistory({
  away,
  home,
  excludeId,
}: {
  away: string
  home: string
  excludeId?: string
}) {
  const meetings = meetingsBetween(away, home).filter((m) => m.id !== excludeId)
  const depth = getGameContext()?.h2h_depth ?? 6

  if (!meetings.length) {
    return (
      <section className="card mb-6 p-4">
        <h2 className="text-sm">No previous meeting</h2>
        <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
          These two have not met inside the 2004-onward corpus.
        </p>
      </section>
    )
  }

  const awayWins = meetings.filter((m) =>
    m.home === away ? m.home_score > m.away_score : m.away_score > m.home_score,
  ).length

  return (
    <section className="mb-6">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm">Last {meetings.length} meetings</h2>
        <span className="font-numeric text-[11px] text-[var(--text-tertiary)]">
          {away} {awayWins} — {meetings.length - awayWins} {home}
        </span>
      </div>
      <div className="card divide-y divide-[var(--border-color)]">
        {meetings.map((meeting) => (
          <MeetingRow key={meeting.id} meeting={meeting} />
        ))}
      </div>
      <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
        The {depth} most recent meetings in the corpus, regular season and
        postseason alike, each opening its own page.
      </p>
    </section>
  )
}

function MeetingRow({ meeting }: { meeting: Meeting }) {
  const homeWon = meeting.home_score > meeting.away_score
  return (
    <Link
      href={`/games/${meeting.id}`}
      className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 transition-colors hover:bg-[var(--card-hover)]"
    >
      <span className="w-20 shrink-0 font-numeric text-[11px] text-[var(--text-tertiary)]">
        {new Date(meeting.date).toLocaleDateString('en-US', {
          month: 'short', day: 'numeric', year: '2-digit',
          timeZone: 'America/New_York',
        })}
      </span>
      <span className="min-w-0 flex-1 font-numeric text-xs">
        <span
          className={
            homeWon ? 'text-[var(--text-tertiary)]' : 'text-[var(--text-primary)]'
          }
        >
          {meeting.away} {meeting.away_score}
        </span>
        <span className="mx-1.5 text-[var(--text-tertiary)]">@</span>
        <span
          className={
            homeWon ? 'text-[var(--text-primary)]' : 'text-[var(--text-tertiary)]'
          }
        >
          {meeting.home} {meeting.home_score}
        </span>
      </span>
      {meeting.type !== 2 ? (
        <span className="font-numeric text-[10px] text-[var(--accent-warn)]">
          {SEASON_TYPE_LABEL[meeting.type]}
        </span>
      ) : null}
    </Link>
  )
}

/**
 * A club's last ten results as a strip of W/L pills.
 *
 * **The pills carry a letter, not just a colour.** A green square and a red
 * square are the same square to a red-green colour-blind reader, which is
 * roughly one man in twelve — and this is the densest colour-coded surface
 * on the site.
 */
function FormPanel({
  abbreviation,
  name,
}: {
  abbreviation: string
  name: string
}) {
  const games = formFor(abbreviation)
  const record = getGameContext()?.records[abbreviation]

  if (!games.length) {
    return (
      <section className="card p-4">
        <h2 className="text-sm">{name}</h2>
        <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
          No results recorded for this club in the corpus.
        </p>
      </section>
    )
  }

  const won = games.filter((g) => g.won).length

  return (
    <section className="card p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm">
          <Link href={`/teams/${abbreviation}`} className="hover:underline">
            {name}
          </Link>
        </h2>
        <span className="font-numeric text-[11px] text-[var(--text-tertiary)]">
          {record
            ? `${record.wins}–${record.losses} in ${record.season - 1}-${String(record.season).slice(2)}`
            : ''}
        </span>
      </div>

      <div className="mb-3 flex flex-wrap gap-1">
        {games.map((game) => (
          <Link
            key={game.id}
            href={`/games/${game.id}`}
            title={`${game.home ? 'vs' : 'at'} ${game.opponent} · ${game.scored}-${game.allowed}`}
            className={cn(
              'flex h-6 w-6 items-center justify-center rounded-sm font-numeric text-[10px] transition-opacity hover:opacity-80',
              game.won
                ? 'bg-[var(--accent-primary)] text-black'
                : 'bg-[var(--muted-bg)] text-[var(--text-secondary)]',
            )}
          >
            {game.won ? 'W' : 'L'}
          </Link>
        ))}
      </div>

      <p className="text-[11px] text-[var(--text-tertiary)]">
        {won}–{games.length - won} in the last {games.length}, oldest on the
        right, each opening its game page.
      </p>
    </section>
  )
}

/* --------------------------------------------------------------- shared */

/**
 * Into the head-to-head surface with this pairing prefilled — and with the
 * venue flipped, which is the one question a fixture page cannot answer
 * about itself. Both are links, not buttons: /predict is a page.
 */
function PredictLinks({ home, away }: { home: string; away: string }) {
  const link =
    'inline-flex min-h-[32px] items-center gap-1 text-xs text-[var(--accent-info)] hover:underline'
  const arrow = (
    <svg
      width="10" height="10" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2.5" aria-hidden="true"
    >
      <path d="M9 6l6 6-6 6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
  return (
    <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 border-t border-[var(--border-color)] pt-3">
      <Link href={{ pathname: '/predict', query: { home, away } }} className={link}>
        Price this matchup
        {arrow}
      </Link>
      <Link
        href={{ pathname: '/predict', query: { home: away, away: home } }}
        className={link}
      >
        Flip venue
        {arrow}
      </Link>
    </div>
  )
}

/**
 * Points by period for the scoreboard, overtime as one column. Null unless both
 * sides publish periods that agree with the final score.
 */
function periodsOf(game: ArchiveGame): { away: number[]; home: number[] } | null {
  if (!game.q_away?.length || !game.q_home?.length || game.q_away.length !== game.q_home.length) return null
  const side = (quarters: number[], total: number) => {
    const rest = total - quarters.reduce((a, b) => a + b, 0)
    if (game.ot > 0) return rest >= 0 ? [...quarters, rest] : null
    return rest === 0 ? quarters : null
  }
  const away = side(game.q_away, game.away_score), home = side(game.q_home, game.home_score)
  return away && home ? { away, home } : null
}

/** The most recent completed regular-season record, as a caption. */
function recordLine(abbreviation: string): string | undefined {
  const record = getGameContext()?.records[abbreviation]
  if (!record) return undefined
  return `${record.wins}–${record.losses} · ${record.season - 1}-${String(record.season).slice(2)}`
}
