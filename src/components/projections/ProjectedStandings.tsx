import Link from 'next/link'
import { Fragment } from 'react'

import { Disclosure } from '@/components/primitives/Disclosure'
import { ProjectionStamp } from '@/components/projections/ProjectionStamp'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import type { PowerRating, SeasonProjections, TeamProjection } from '@/lib/artifacts'
import { num, pct, stamp } from '@/lib/format'
import { cn } from '@/lib/utils'

const CONFERENCES = ['Eastern Conference', 'Western Conference'] as const
/** Direct playoff places end at 6th and play-in places at 10th. */
const CUTS = [6, 10]
const cell = 'numeric px-1 text-right sm:px-2'
/** Columns that move to a second line below `lg`. */
const wide = `${cell} hidden lg:table-cell`

const range = (team: TeamProjection) => `${num(team.wins_p10, 0)}–${num(team.wins_p90, 0)}`

/**
 * Where the published simulation has each team finishing. Every figure is read from the
 * season projection; the order is average projected wins. Observed records are on Today and Games.
 */
export function ProjectedStandings({ projections, ratings }: { projections: SeasonProjections; ratings: PowerRating[] }) {
  const marks = new Map(ratings.map((team) => [team.team_id, team]))
  return (
    <section id="projected-standings" aria-labelledby="projected-standings-title" className="mb-8 scroll-mt-20">
      <h2 id="projected-standings-title" className="text-lg">Projected standings</h2>
      <p className="mb-2 mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
        Projections, not results. Current records are on{' '}
        <Link href="/" prefetch={false} className="text-[var(--accent-info)] underline underline-offset-4">Today</Link>.
      </p>
      <ProjectionStamp season={projections.season} simulations={projections.simulations} gamesPlayed={projections.games_played}
        gamesRemaining={projections.games_remaining} generatedAt={projections.generated_at}>
        <p>
          Record so far is the record the simulation started from. Likely wins is the middle 80% of simulated seasons. Playoffs
          is the chance of reaching the 16-team playoffs, including through the play-in; Play-in is the chance of finishing
          7th–10th; Conf. title is the chance of winning the conference; NBA title is the chance of winning the championship.
          0% means almost no simulation produced that result, not that it is impossible.
        </p>
      </ProjectionStamp>

      <div className="mt-3 grid gap-4">
        {CONFERENCES.map((conference) => {
          const members = projections.teams.filter((team) => team.conference === conference).sort((a, b) => b.wins - a.wins)
          if (!members.length) return null
          return (
            <div key={conference} className="min-w-0">
              <h3 className="mb-2 text-sm">{conference}</h3>
              <div className="card overflow-x-auto" role="region" aria-label={`${conference} projected standings`} tabIndex={0}>
                <table>
                  <thead>
                    <tr>
                      <th scope="col" className={`${cell} w-6`}>#</th>
                      <th scope="col" className="px-1 sm:px-2">Team</th>
                      <th scope="col" className={wide}>Record so far</th>
                      <th scope="col" className={cell}>Proj. W–L</th>
                      <th scope="col" className={wide}>Likely wins</th>
                      <th scope="col" className={cell}>Playoffs</th>
                      <th scope="col" className={wide}>Play-in</th>
                      <th scope="col" className={wide}>Conf. title</th>
                      <th scope="col" className={cell}>NBA title</th>
                    </tr>
                  </thead>
                  <tbody>
                    {members.map((team, index) => {
                      const mark = marks.get(team.team_id)
                      const cut = CUTS.includes(index + 1)
                      return (
                        <Fragment key={team.team_id}>
                          <tr data-projected-team={mark?.abbreviation ?? team.name} data-cut={cut || undefined}
                            className={cn('max-lg:[&>td]:border-b-0', cut && 'lg:border-b-2 lg:border-b-[var(--border-hover)]')}>
                            <td className={`${cell} text-[var(--text-tertiary)]`}>{index + 1}</td>
                            <td className="px-1 sm:px-2">
                              {mark ? (
                                <Link href={`/teams/${mark.abbreviation}`} prefetch={false} className="flex min-h-[32px] items-center gap-1.5 text-[var(--text-primary)] hover:text-[var(--accent-brand)] sm:gap-2">
                                  <TeamLogo logo={mark.logo} abbreviation={mark.abbreviation} name={team.name} size={20} decorative />
                                  <span aria-hidden="true" className="font-numeric text-xs sm:hidden">{mark.abbreviation}</span>
                                  <span className="sr-only whitespace-nowrap sm:not-sr-only sm:whitespace-nowrap">{team.name}</span>
                                </Link>
                              ) : <span className="text-[var(--text-primary)]">{team.name}</span>}
                            </td>
                            <td className={wide}>{team.current_wins}–{team.current_losses}</td>
                            <td className={`${cell} whitespace-nowrap text-[var(--text-primary)]`}>{team.wins.toFixed(1)}–{team.losses.toFixed(1)}</td>
                            <td className={wide}>{range(team)}</td>
                            <td className={cell}>{pct(team.p_playoffs, 0)}</td>
                            <td className={wide}>{pct(team.p_play_in, 0)}</td>
                            <td className={wide}>{pct(team.p_conference_title)}</td>
                            <td className={`${cell} text-[var(--text-primary)]`}>{pct(team.p_championship)}</td>
                          </tr>
                          <tr data-projected-detail className={cn('lg:hidden', cut && 'border-b-2 border-b-[var(--border-hover)]')}>
                            <td />
                            <td colSpan={4} className="px-1 pb-2 pt-0 font-numeric text-[10px] leading-relaxed text-[var(--text-tertiary)] sm:px-2">
                              So far {team.current_wins}–{team.current_losses} · Likely wins {range(team)} · Play-in {pct(team.p_play_in, 0)} · Conf. title {pct(team.p_conference_title)}
                            </td>
                          </tr>
                        </Fragment>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )
        })}
      </div>

      <p className="mt-3 max-w-3xl text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Order is average projected wins; the heavier lines sit under 6th and 10th place. Injuries and roster changes are not inputs.
      </p>
      <Disclosure title="Forecast details">
        <p className="font-numeric">Model version {projections.model_version} · generated {stamp(projections.generated_at)}</p>
      </Disclosure>
    </section>
  )
}
