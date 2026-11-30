'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'

import { PhotoCredits } from '@/components/players/PhotoCredits'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { fetchTeamRoster, rosterPlayerHref, type TeamRoster } from '@/lib/espnRoster'
import { opponentByAbbreviation } from '@/lib/matchupOpponents'

const stamp = (value: string) =>
  `${new Date(value).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' })} ET`

/**
 * Game → team → player. A client island so the static game route stays free of
 * query parameters and timers: the selection lives in the URL's fragment, and a
 * roster is requested only for the team a reader opens.
 */
export function TeamRosters({ gameId, awayAbbreviation, homeAbbreviation, gameFinal = false }: {
  gameId: string
  awayAbbreviation: string
  homeAbbreviation: string
  gameFinal?: boolean
}) {
  const away = opponentByAbbreviation(awayAbbreviation)
  const home = opponentByAbbreviation(homeAbbreviation)
  const [selected, setSelected] = useState<string | null>(null)
  const [rosters, setRosters] = useState<Record<string, TeamRoster | 'loading'>>({})

  const load = useCallback((espnId: string) => {
    setRosters(current => ({ ...current, [espnId]: 'loading' }))
    fetchTeamRoster(espnId).then(roster => setRosters(current => ({ ...current, [espnId]: roster })))
  }, [])

  const open = useCallback((abbreviation: string) => {
    const team = opponentByAbbreviation(abbreviation)
    if (!team) return
    setSelected(team.abbreviation)
    window.history.replaceState(null, '', `#roster-${team.abbreviation}`)
  }, [])

  // Returning from a player reopens their team.
  useEffect(() => {
    const match = window.location.hash.match(/^#roster-(.+)$/)
    const team = match && [away, home].find(side => side?.abbreviation === match[1])
    if (!team) return
    setSelected(team.abbreviation)
    document.getElementById('team-rosters')?.scrollIntoView({ behavior: 'auto' })
  }, [away, home])

  const team = [away, home].find(side => side?.abbreviation === selected) ?? null
  const opponent = team && (team === away ? home : away)
  const roster = team ? rosters[team.espnId] : undefined

  useEffect(() => {
    if (team && rosters[team.espnId] === undefined) load(team.espnId)
  }, [team, rosters, load])

  return (
    <section id="team-rosters" aria-labelledby="team-rosters-title" className="card mb-6 scroll-mt-20 p-4">
      <h2 id="team-rosters-title" className="text-sm">Team players</h2>
      {!away || !home ? (
        <p role="status" className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
          Rosters are available only when both teams are current NBA franchises. This game’s {away ? homeAbbreviation : awayAbbreviation} has no verified current franchise mapping.
        </p>
      ) : (
        <>
          <p className="mt-2 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]">Choose a team, then a player, to research them against the other team in this game.</p>
          <div role="group" aria-label="Choose a team" className="tiles mt-3 [--cols:2] [--gap:0.5rem] [--tile:8rem]">
            {[{ side: 'Away', value: away }, { side: 'Home', value: home }].map(({ side, value }) => (
              <button key={value.espnId} type="button" aria-pressed={selected === value.abbreviation} onClick={() => open(value.abbreviation)}
                className={`min-h-[44px] rounded-md border px-3 py-2 text-left text-xs ${selected === value.abbreviation ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'}`}>
                <span className="block font-numeric text-[10px] uppercase tracking-[0.1em] text-[var(--text-tertiary)]">{side}</span>
                {value.name}
              </button>
            ))}
          </div>

          {team && opponent ? (
            <div className="mt-4" aria-live="polite">
              {roster === undefined || roster === 'loading' ? (
                <p role="status" className="text-xs text-[var(--text-secondary)]">Loading the {team.name} roster…</p>
              ) : roster.status === 'unavailable' ? (
                <div role="status">
                  <p className="text-xs leading-relaxed text-[var(--text-secondary)]">The ESPN roster for the {team.name} could not be loaded. No players are inferred from past games.</p>
                  <button type="button" onClick={() => load(team.espnId)} className="mt-2 min-h-[44px] text-xs text-[var(--accent-info)] hover:underline">Try again</button>
                </div>
              ) : (
                <>
                  <h3 className="text-xs">{team.name} players vs. {opponent.name}</h3>
                  <ul className="mt-2 divide-y divide-[var(--border-color)]">
                    {roster.players.map(player => (
                      <li key={player.id}>
                        <Link href={rosterPlayerHref(player.id, opponent.abbreviation, gameId)} prefetch={false} className="flex min-h-[44px] items-center justify-between gap-3 py-2 text-sm text-[var(--accent-info)] hover:underline">
                          <span className="flex min-w-0 items-center gap-3">
                            <PlayerHeadshot identity={{ provider: 'espn', id: player.id }} name={player.name} context="game-roster" />
                            <span className="min-w-0 break-words">{player.name}</span>
                          </span>
                          <span className="shrink-0 font-numeric text-xs text-[var(--text-tertiary)]">{player.position ?? '—'}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                  <PhotoCredits players={roster.players} context="game-roster" />
                  <p className="mt-3 max-w-2xl text-xs leading-relaxed text-[var(--text-tertiary)]">
                    Source: ESPN current roster{roster.season ? `, ${roster.season}` : ''}{roster.retrievedAt ? `, retrieved ${stamp(roster.retrievedAt)}` : ''}. Being listed does not mean a player is active, starting or expected to play.
                    {gameFinal ? ' This is today’s roster, not who played in this game; the box score shows that.' : ''}
                  </p>
                </>
              )}
            </div>
          ) : null}
        </>
      )}
    </section>
  )
}
