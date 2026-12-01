import Link from 'next/link'

import { Disclosure } from '@/components/primitives/Disclosure'
import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { etStamp } from '@/components/predictions/format'
import { hasNoEstimate, hasRanges } from '@/components/predictions/ProjectionTable'
import { note } from '@/components/players/Estimate'
import { STATS, type Cell, type Stat } from '@/lib/betaForecastSchema'
import { num, pct, signed } from '@/lib/format'
import type { ComparedEstimate, PlayerComparisonView, SavedOutcome } from '@/lib/gameComparison'
import { cellRange } from '@/lib/playerProjection'

const LABEL: Record<Stat, string> = { pts: 'PTS', reb: 'REB', ast: 'AST' }
const daysBefore = (saved: string, tip: string) => {
  const hours = (Date.parse(tip) - Date.parse(saved)) / 3_600_000
  return hours >= 48 ? `${Math.floor(hours / 24)} days` : hours >= 1 ? `${Math.floor(hours)} hours` : 'less than an hour'
}

/**
 * Predictions saved before the game beside what happened. Saved figures and
 * actual results are labelled on every row; nothing is recalculated.
 */
export function SavedPrediction({ outcome, players, game }: {
  outcome: SavedOutcome
  players: PlayerComparisonView | null
  game: { id: string; date: string; home: string; away: string }
}) {
  return (
    <section id="saved-prediction" aria-labelledby="saved-prediction-title" className="mb-4 scroll-mt-20">
      <h2 id="saved-prediction-title" className="text-base">Pre-game prediction vs result</h2>

      {outcome.status !== 'matched' ? (
        <p role="status" data-saved-outcome={outcome.status} className="card mt-2 p-4 text-sm text-[var(--text-secondary)]">
          {outcome.status === 'mismatch'
            ? 'A saved game prediction exists but does not agree with the recorded result, so the two are not compared.'
            : 'No game prediction saved before tip-off is published for this game, so there is nothing to compare.'}
        </p>
      ) : (
        <div data-saved-outcome="matched">
          <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">
            Saved {etStamp(outcome.savedAt)}, {daysBefore(outcome.savedAt, game.date)} before tip-off
          </p>
          <SidewaysScroll label="Saved prediction and result table" className="card mt-1">
            <table data-outcome-table className="min-w-[14rem] table-fixed">
              <caption className="sr-only">Saved game prediction and actual result</caption>
              <thead>
                <tr>
                  <th scope="col" className="w-[38%] px-2">Measure</th>
                  <th scope="col" className="px-2 text-right">Saved before</th>
                  <th scope="col" className="px-2 text-right">Actual</th>
                </tr>
              </thead>
              <tbody>
                {([
                  ['win', `Chance ${game.home} wins`, pct(outcome.pHome), `${game.home} ${outcome.homeWon ? 'won' : 'lost'}`],
                  ['margin', `${game.home} margin`, signed(outcome.expMargin), signed(outcome.margin, 0)],
                  ['total', 'Total points', num(outcome.expTotal, 1), String(outcome.total)],
                ] as const).map(([key, label, saved, actual]) => (
                  <tr key={key} data-outcome-row={key}>
                    <th scope="row" className="px-2 py-2 text-left text-xs font-normal normal-case tracking-normal text-[var(--text-secondary)]">{label}</th>
                    <td className="numeric px-2 text-right text-[13px] text-[var(--text-secondary)]">{saved}</td>
                    <td className="numeric px-2 text-right text-[13px] font-semibold text-[var(--text-primary)]">{actual}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </SidewaysScroll>
          {outcome.modelVersion ? <Disclosure title="Forecast details">
            <p className="font-numeric" data-model-version>Model version {outcome.modelVersion}</p>
          </Disclosure> : null}
        </div>
      )}

      <h3 className="mt-3 text-sm">Player estimates vs results</h3>
      {!players ? (
        <p role="status" data-saved-players="none" className="card mt-2 p-4 text-sm text-[var(--text-secondary)]">
          No player estimates saved before tip-off are available for this game. None are rebuilt afterwards.
        </p>
      ) : <PlayerResults view={players} game={game} />}
      <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        One game, matched or missed, is not evidence of how good a prediction method is.
      </p>
    </section>
  )
}

function PlayerResults({ view, game }: { view: PlayerComparisonView; game: { id: string; home: string; away: string } }) {
  const without = view.rows.filter((r) => hasNoEstimate(r.player))
  const fromBox = view.rows.some((r) => r.actual.status === 'played' && r.actual.source === 'box_score')
  return (
    <div data-saved-players="matched">
      <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">Estimates issued {etStamp(view.issuedAt)}, before tip-off</p>
      {[game.away, game.home].map((team) => {
        const rows = view.rows.filter((r) => r.player.team === team && !hasNoEstimate(r.player))
          .sort((a, b) => (b.player.minutes.value ?? -1) - (a.player.minutes.value ?? -1) || a.player.name.localeCompare(b.player.name))
        if (!rows.length) return null
        return (
          <SidewaysScroll key={team} label={`${team} player results table`} className="card mt-2">
            <table data-comparison-team={team} className="min-w-[19rem] table-fixed sm:min-w-[30rem]">
              <caption className="sr-only">{team}: actual results above the saved estimates</caption>
              <thead>
                <tr>
                  <th scope="col" className="px-2">{team} player</th>
                  <th scope="col" className="hidden w-24 px-1 text-right sm:table-cell">MIN</th>
                  {STATS.map((s) => <th key={s} scope="col" className="w-[3.875rem] px-0.5 text-right sm:w-24 sm:px-1">{LABEL[s]}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => <ResultRow key={row.player.athlete_id} row={row} gameId={game.id} />)}
              </tbody>
            </table>
          </SidewaysScroll>
        )
      })}
      <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        In each cell the large figure is the actual result and &ldquo;Est&rdquo; is the saved estimate
        {hasRanges(view.rows.map((r) => r.player)) ? ', with its nominal 80% range beneath' : '; no ranges were saved with these'}.
        Estimated minutes and statistics assumed the player would appear. Actual lines come from the published game history
        {fromBox ? ', or ESPN’s box score where the history does not hold the game' : ''}. Testing of these estimates was inconclusive.
        {without.length ? ` ${without.length} listed players had no saved estimate.` : ''}
      </p>
    </div>
  )
}

function ResultRow({ row, gameId }: { row: ComparedEstimate; gameId: string }) {
  const { player, actual } = row
  const played = actual.status === 'played' ? actual : null
  const pair = (cell: Cell, value: number | null) => {
    const range = cellRange(cell)
    return (
      <>
        <span data-actual className="block text-[13px] font-semibold text-[var(--text-primary)]">
          <span className="sr-only">Actual </span>{value ?? '—'}
        </span>
        <span data-estimate className="block text-[10px] text-[var(--text-secondary)]">Est {cell.value === null ? '—' : cell.value.toFixed(1)}</span>
        {range ? <span className="block whitespace-nowrap text-[10px] text-[var(--text-tertiary)]">{range.lower.toFixed(1)}–{range.upper.toFixed(1)}</span> : null}
      </>
    )
  }
  const minutes = `MIN ${played?.min ?? '—'} · Est ${player.minutes.value === null ? '—' : player.minutes.value.toFixed(1)}`
  return (
    <tr data-compared-player={player.athlete_id} data-actual-status={actual.status}>
      <th scope="row" className="px-2 py-1.5 text-left align-top font-normal normal-case tracking-normal">
        <Link href={`/players/espn/${player.athlete_id}?from=${gameId}`} prefetch={false}
          className="inline-flex min-h-[24px] max-w-full items-center text-[13px] font-medium text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
          <span className="break-words">{player.name}</span>
        </Link>
        {note(`Chance of playing was ${player.participation === null ? '—' : `${Math.round(player.participation * 100)}%`}`)}
        {actual.status === 'did_not_play' ? <span className="block text-[10px] text-[var(--accent-warn)]">Did not play</span> : null}
        {actual.status === 'not_recorded' ? <span className="block text-[10px] text-[var(--accent-warn)]">No recorded line</span> : null}
        <span className="block font-numeric text-[10px] text-[var(--text-secondary)] sm:hidden">{minutes}</span>
      </th>
      <td className="numeric hidden px-1 py-1.5 text-right align-top sm:table-cell">{pair(player.minutes, played?.min ?? null)}</td>
      {STATS.map((s) => <td key={s} data-stat={s} className="numeric px-0.5 py-1.5 text-right align-top sm:px-1">{pair(player.stats[s], played?.[s] ?? null)}</td>)}
    </tr>
  )
}
