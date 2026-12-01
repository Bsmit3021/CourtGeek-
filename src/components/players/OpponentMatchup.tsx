import Link from 'next/link'

import { Disclosure } from '@/components/primitives/Disclosure'
import { MatchupAnchor } from '@/components/players/MatchupAnchor'
import {
  MATCHUP_OPPONENTS,
  teamAbbreviationForEspnId,
  type MatchupCoverage,
  type MatchupObservation,
  type MatchupView,
  type OpponentSelection,
} from '@/lib/courtgeekMatchups'
import type { SelectedGame } from '@/lib/selectedGame'

const day = (value: string) =>
  new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })

/** A statistic, or the absence of one. Never a substituted zero. */
const stat = (value: number | null) =>
  value === null ? '—' : String(Number.isInteger(value) ? value : Number(value.toFixed(1)))

/** ESPN numbers a season by its end year: 2026 is 2025–26. */
const seasonLabel = (season: number) => `${season - 1}–${String(season).slice(-2)}`
const SEASON_TYPE: Record<number, string> = { 3: 'Playoffs', 5: 'Play-in' }

function selectionNote({ basis, team }: OpponentSelection): string {
  if (basis === 'next_scheduled') return `Showing the next scheduled opponent of ${team}, the team in this player’s latest recorded game. That does not confirm their current roster.`
  if (basis === 'recent_opponent') return 'Showing the opponent from this player’s latest recorded game. No next game could be established.'
  if (basis === 'initial') return 'Browsing default, not a scheduled matchup: the first team alphabetically. No scheduled or recent opponent could be established for this player.'
  return ''
}

function countLabel(shown: number, meetings: number): string {
  if (meetings > shown) return `Latest ${shown} of ${meetings} recorded played meetings.`
  return `${meetings} recorded played ${meetings === 1 ? 'meeting' : 'meetings'}.`
}

/** What the meeting record covers, for a source note. */
export function coverageDetail({ seasons, currentSeason, currentSeasonInProgress }: MatchupCoverage): string {
  return `Coverage runs from ${seasonLabel(seasons[0])} to ${seasonLabel(seasons[seasons.length - 1])}${currentSeasonInProgress ? ` (${seasonLabel(currentSeason)} in progress)` : ''}, regular season, play-in and playoffs. Earlier meetings are not included, so these counts are not career totals. Games the player did not play are excluded.`
}

function CoverageNote({ coverage, opponent, detail }: { coverage: MatchupCoverage; opponent: string; detail: boolean }) {
  const { unavailableGames, identityOmissions, pendingGames } = coverage
  const gaps = [
    unavailableGames ? `${unavailableGames} ${opponent} ${unavailableGames === 1 ? 'game has' : 'games have'} no ESPN player data` : null,
    identityOmissions ? `${identityOmissions} ${opponent} ${identityOmissions === 1 ? 'game omits' : 'games omit'} an unidentified, non-playing source line` : null,
    pendingGames ? `${pendingGames} completed ${opponent} ${pendingGames === 1 ? 'game is' : 'games are'} not yet in this record` : null,
  ].filter(Boolean)
  return (
    <div className="mt-3 max-w-2xl space-y-2 text-xs leading-relaxed text-[var(--text-tertiary)]">
      <p>Source: ESPN game summaries. Recorded coverage only, not career totals.</p>
      {gaps.length ? (
        <p data-coverage-gaps>
          <strong className="font-normal text-[var(--accent-warn)]">Historical record incomplete:</strong>{' '}
          {gaps.join('; ')}.
        </p>
      ) : null}
      {detail ? <Disclosure title="Source information"><p>{coverageDetail(coverage)}</p></Disclosure> : null}
    </div>
  )
}

function MeetingRows({ observations, opponent, selectedGameId }: { observations: MatchupObservation[]; opponent: string; selectedGameId?: string }) {
  return (
    <div className="card overflow-x-auto" role="region" aria-label={`Latest recorded played meetings against the ${opponent}`} tabIndex={0}>
      {/* Tighter cells on phones: six columns fit at 320px. */}
      <table className="[&_td]:px-1 [&_th]:px-1 sm:[&_td]:px-2 sm:[&_th]:px-2">
        <caption className="sr-only">Played meetings, newest first. Missing values show as a dash.</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Team then</th>
            <th scope="col" className="numeric text-right">MIN</th>
            <th scope="col" className="numeric text-right">PTS</th>
            <th scope="col" className="numeric text-right">REB</th>
            <th scope="col" className="numeric text-right">AST</th>
          </tr>
        </thead>
        <tbody>
          {observations.map(o => (
            <tr key={o.game_id}>
              <td className="whitespace-nowrap">
                <Link href={`/games/${o.game_id}#player-box-scores`} prefetch={false} className="text-[var(--accent-info)] underline underline-offset-4">{day(o.date_utc)}</Link>
                {SEASON_TYPE[o.season_type] ? <span className="ml-1.5 font-numeric text-[9px] uppercase tracking-[0.1em] text-[var(--text-tertiary)]">{SEASON_TYPE[o.season_type]}</span> : null}
                {o.game_id === selectedGameId ? <span className="ml-1.5 font-numeric text-[9px] uppercase tracking-[0.1em] text-[var(--accent-primary)]">Selected game</span> : null}
              </td>
              <td className="whitespace-nowrap font-numeric text-xs">{teamAbbreviationForEspnId(o.team_espn_id) ?? 'Unavailable'}</td>
              <td className="numeric text-right">{stat(o.minutes)}</td>
              <td className="numeric text-right">{stat(o.pts)}</td>
              <td className="numeric text-right">{stat(o.reb)}</td>
              <td className="numeric text-right">{stat(o.ast)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/**
 * Server-rendered, with a plain GET form, so changing opponents needs no client
 * JavaScript and no artifact data reaches the browser beyond this player's rows.
 */
export function OpponentMatchup({ view, selection, action, params, selectedGame, detail = true }: {
  view: MatchupView
  selection: OpponentSelection
  /** This page's path. */
  action: string
  /** Every other query parameter, carried through an opponent change. */
  params: ReadonlyArray<readonly [string, string]>
  /** The game this opponent came from, when the reader arrived from one. */
  selectedGame?: SelectedGame | null
  /** False where the page gathers every source note in one place. */
  detail?: boolean
}) {
  const { opponent } = view
  const seasons = view.status === 'observed' ? [...new Set(view.observations.map(o => o.season))] : []
  // Only while the opponent shown is one of that game's teams: a manual change
  // of opponent is no longer about the selected game.
  const fromGame = selectedGame?.teams.includes(opponent.abbreviation) ? selectedGame : null
  const gameNote = !fromGame ? null : fromGame.status === 'final'
    ? `Opponent from the selected game (${fromGame.label}, final). These are the latest recorded meetings overall, so they may include that game or later ones. They are not the three games before it.`
    : `Opponent from the selected game (${fromGame.label}). Only earlier completed meetings are shown.`
  return (
    <section id="opponent-matchup" aria-labelledby="opponent-matchup-title" className="mb-8 scroll-mt-20">
      <MatchupAnchor id="opponent-matchup" />
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <h2 id="opponent-matchup-title" className="text-sm">
          Last 3 Games vs. {opponent.name}{' '}
          <span className="ml-1 font-numeric text-[10px] uppercase tracking-[0.1em] text-[var(--text-tertiary)]">observed</span>
        </h2>
        <form method="get" action={`${action}#opponent-matchup`} className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {params.map(([key, value], i) => <input key={`${key}-${i}`} type="hidden" name={key} value={value} />)}
          <label htmlFor="matchup-opponent" className="text-xs text-[var(--text-secondary)]">Opponent</label>
          <select id="matchup-opponent" name="vs" defaultValue={opponent.abbreviation} className="card min-h-[44px] w-[min(11rem,100%)] min-w-0 px-2 text-xs">
            {MATCHUP_OPPONENTS.map(team => <option key={team.abbreviation} value={team.abbreviation}>{team.name}</option>)}
          </select>
          <button type="submit" className="min-h-[44px] px-2 text-xs text-[var(--accent-info)] hover:underline">View</button>
        </form>
      </div>

      {selection.rejected ? <p role="alert" className="mb-2 max-w-2xl text-xs text-[var(--accent-warn)]">“{selection.rejected}” is not a known NBA team code, so it was ignored.</p> : null}
      {selection.basis !== 'requested' ? <p className="mb-3 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]">{selectionNote(selection)}</p> : null}

      {gameNote ? <p data-selected-game className="mb-3 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]">{gameNote}</p> : null}

      {view.status === 'artifact_unavailable' ? (
        <div role="status" className="card p-5">
          <h3 className="text-sm">Matchup data unavailable</h3>
          <p className="mt-3 max-w-xl text-sm leading-relaxed text-[var(--text-secondary)]">The {opponent.name} matchup record could not be read. This is a gap in publication, not a statement about this player.</p>
        </div>
      ) : (
        <>
          {view.status === 'observed' ? (
            <>
              <p className="mb-3 text-xs text-[var(--text-secondary)]">
                {countLabel(view.observations.length, view.meetings)}
                {seasons.length > 1 ? ` Spans ${seasons.length} seasons: ${[...seasons].reverse().map(seasonLabel).join(', ')}.` : ''}
              </p>
              <MeetingRows observations={view.observations} opponent={opponent.name} selectedGameId={fromGame?.id} />
            </>
          ) : (
            <div role="status" className="card p-5">
              <h3 className="text-sm">No recorded played meetings</h3>
              <p className="mt-3 max-w-xl text-sm leading-relaxed text-[var(--text-secondary)]">No played meetings against the {opponent.name} are recorded within available coverage. This does not mean the player has never faced them.</p>
            </div>
          )}
          <CoverageNote coverage={view.coverage} opponent={opponent.abbreviation} detail={detail} />
        </>
      )}
    </section>
  )
}
