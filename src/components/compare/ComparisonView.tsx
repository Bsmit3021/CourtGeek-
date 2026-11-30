import Link from 'next/link'
import type { ReactNode } from 'react'
import { ComparisonChart } from '@/components/compare/ComparisonChart'
import { SideMark } from '@/components/compare/SideMark'
import { Estimate, note } from '@/components/players/Estimate'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { plain, TrendBadge, trendReason } from '@/components/players/PlayerTrends'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import type { Cell } from '@/lib/betaForecastSchema'
import type { Side } from '@/lib/compareParams'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import { samplesDiffer, type ComparedPlayer } from '@/lib/playerComparison'
import { cellRange, withheldReason } from '@/lib/playerProjection'
import { signedChange, TREND_MIN_GAMES, TREND_STATS, TREND_THRESHOLD, type TrendStat } from '@/lib/playerTrends'

export type TeamLogos = Record<string, string | null>

const NAME: Record<TrendStat, string> = { pts: 'Points', reb: 'Rebounds', ast: 'Assists' }
const RECENT = [
  { key: 'min', label: 'Minutes' },
  { key: 'pts', label: 'Points' },
  { key: 'reb', label: 'Rebounds' },
  { key: 'ast', label: 'Assists' },
] as const

const zone = 'America/New_York'
const day = (value: string) => new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: zone })
const stamp = (value: string) =>
  `${new Date(value).toLocaleString('en-US', { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: zone })} ET`
const period = (p: ComparedPlayer) => {
  if (!p.games.length) return 'no recorded appearances'
  const from = day(p.games[0].dateUtc), to = day(p.games[p.games.length - 1].dateUtc)
  return `${p.games.length} ${p.games.length === 1 ? 'appearance' : 'appearances'}, ${from === to ? from : `${from} – ${to}`}`
}
const teamName = (code: string) => MATCHUP_OPPONENTS.find((team) => team.abbreviation === code)?.name ?? code

type Pair = Record<Side, ComparedPlayer>
const SIDES: Side[] = ['a', 'b']
const cell = 'px-1.5 py-2 align-top sm:px-3'

export function PlayerCard({ side, player, logos }: { side: Side; player: ComparedPlayer; logos: TeamLogos }) {
  const team = player.team ?? player.lastTeam
  return (
    <div data-compare-card={player.id} className="card min-w-0 p-3">
      <p className="eyebrow flex items-center gap-1.5"><SideMark side={side} />{side === 'a' ? 'Player 1' : 'Player 2'}</p>
      <div className="mt-2 flex min-w-0 flex-col items-start gap-2 sm:flex-row sm:gap-3">
        <PlayerHeadshot identity={{ provider: 'espn', id: player.id }} name={player.name} context="player-profile" size="lg" />
        <div className="min-w-0 flex-1 self-stretch">
          <h2 className="break-words text-base leading-tight">
            <Link href={`/players/espn/${player.id}`} prefetch={false}
              className="inline-flex min-h-[32px] items-center text-[var(--text-primary)] underline decoration-[var(--border-hover)] underline-offset-4 hover:text-[var(--accent-brand)]">
              {player.name}
            </Link>
          </h2>
          <p className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-[var(--text-secondary)]">
            {team ? <TeamLogo logo={logos[team]} abbreviation={team} name={teamName(team)} size={20} /> : null}
            <span>{player.team ? teamName(player.team) : player.lastTeam ? `Last recorded game: ${teamName(player.lastTeam)}` : 'Team unavailable'}
              {player.position ? ` · ${player.position}` : ''}</span>
          </p>
          <dl className="mt-2 space-y-1.5 text-[11px] leading-snug">
            <div>
              <dt className="text-[var(--text-tertiary)]">Next game</dt>
              <dd data-next-game={player.nextGame?.gameId ?? 'none'} className="text-[var(--text-secondary)]">
                {player.nextGame
                  ? <>{player.nextGame.home ? 'vs' : '@'} {player.nextGame.opponent} · {stamp(player.nextGame.dateUtc)}</>
                  : player.team ? 'None in the published schedule' : 'Unknown without a current team listing'}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--text-tertiary)]">Recent games used</dt>
              <dd data-history-length={player.games.length} className="text-[var(--text-secondary)]">
                {period(player)}
                {player.completed > player.games.length ? ` (latest of ${player.completed} this season)` : ''}
                {player.didNotPlay ? `. ${player.didNotPlay} did-not-play ${player.didNotPlay === 1 ? 'game' : 'games'} left out` : ''}
              </dd>
            </div>
          </dl>
        </div>
      </div>
    </div>
  )
}

function Section({ id, title, intro, children }: { id: string; title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="mb-6 scroll-mt-20">
      <h2 id={`${id}-title`} className="text-base">{title}</h2>
      {intro ? <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">{intro}</p> : null}
      <div className="mt-2">{children}</div>
    </section>
  )
}

/** A measure down the side, one equal column per player. */
function Table({ name, caption, players, children }: { name: string; caption: string; players: Pair; children: ReactNode }) {
  return (
    <div className="card overflow-hidden">
      <table data-compare-table={name} className="table-fixed">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" className={`w-[30%] ${cell}`}><span className="sr-only">Measure</span></th>
            {SIDES.map((side) => (
              <th key={side} scope="col" className={`${cell} text-right normal-case`}>
                {/* Inline, so the mark stays against the name when it wraps. */}
                <span className="break-words text-[var(--text-primary)]">
                  <span className="mr-1.5 inline-block"><SideMark side={side} /></span>{players[side].name}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        {children}
      </table>
    </div>
  )
}

function Row({ id, label, children }: { id: string; label: ReactNode; children: (side: Side) => ReactNode }) {
  return (
    <tr data-compare-row={id}>
      <th scope="row" className={`${cell} text-left text-xs normal-case text-[var(--text-secondary)]`}>{label}</th>
      {SIDES.map((side) => (
        // The trend label may wrap here: half a phone's width cannot hold "Insufficient history".
        <td key={side} data-side={side} className={`${cell} numeric break-words text-right text-[13px] [&_[data-trend]]:flex-wrap [&_[data-trend]]:justify-end [&_[data-trend]]:whitespace-normal`}>{children(side)}</td>
      ))}
    </tr>
  )
}

function Recent({ players }: { players: Pair }) {
  return (
    <Section id="recent-performance" title="Recent performance"
      intro="Per-game averages over each player's own latest appearances, up to 20. GP is the number of games with a value.">
      <Table name="recent" caption="Per-game averages over recent appearances" players={players}>
        <tbody>
          {RECENT.map(({ key, label }) => {
            // Compared as shown, so two identical figures are never ranked.
            const shown = (side: Side) => {
              const { average } = players[side].form[key]
              return average === null ? null : Number(average.toFixed(1))
            }
            return (
              <Row key={key} id={key} label={label}>
                {(side) => {
                  const value = shown(side), other = shown(side === 'a' ? 'b' : 'a')
                  const higher = value !== null && other !== null && value > other
                  return <>
                    <span data-higher={higher || undefined} className={higher ? 'font-semibold text-[var(--text-primary)]' : undefined}>
                      {higher ? <><span aria-hidden="true" className="mr-1 text-[9px]">▲</span><span className="sr-only">Higher: </span></> : null}
                      {value === null ? '—' : value.toFixed(1)}
                    </span>
                    {note(`${players[side].form[key].sample} GP`)}
                  </>
                }}
              </Row>
            )
          })}
        </tbody>
      </Table>
      <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">▲ marks the higher average. Higher is not a rating of either player.</p>
    </Section>
  )
}

function Trends({ players }: { players: Pair }) {
  const windows = SIDES.map((side) => {
    const trend = TREND_STATS.map((s) => players[side].trends[s]).find((t) => t.status !== 'insufficient')
    return trend && 'window' in trend ? trend.window : null
  })
  const unequal = windows[0] !== null && windows[1] !== null && windows[0] !== windows[1]
  return (
    <Section id="performance-trends" title="Performance trends"
      intro="Each player's latest run of appearances against the equal run before it. This describes games already played.">
      {unequal ? (
        <p role="note" data-window-notice className="mb-2 text-xs text-[var(--accent-warn)]">
          The windows differ in length: {players.a.name} compares {windows[0]}-game runs, {players.b.name} {windows[1]}-game runs.
        </p>
      ) : null}
      <Table name="trends" caption="Change in per-game average between two equal windows" players={players}>
        <tbody>
          {TREND_STATS.map((stat) => (
            <Row key={stat} id={stat} label={NAME[stat]}>
              {(side) => {
                const trend = players[side].trends[stat]
                return trend.status === 'insufficient'
                  ? <><TrendBadge status="insufficient" />{note(trendReason(trend))}</>
                  : <>
                    <TrendBadge status={trend.status} />
                    <span className="block text-[var(--text-primary)]">{signedChange(trend.change)}</span>
                    {note(<>Last {trend.window}: {trend.recentAverage.toFixed(1)}<br />Prior {trend.window}: {trend.previousAverage.toFixed(1)}</>)}
                  </>
              }}
            </Row>
          ))}
        </tbody>
      </Table>
      <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Trending up or down means the average moved by at least {TREND_THRESHOLD.pts} points, {TREND_THRESHOLD.reb} rebound
        or {TREND_THRESHOLD.ast} assist per game. Changes that size are often just ordinary game-to-game variation, and say
        nothing certain about the next game.
      </p>
    </Section>
  )
}

const MEASURES = [
  { key: 'median', label: 'Median' },
  { key: 'typical', label: 'Middle half of games' },
  { key: 'observed', label: 'Lowest to highest' },
  { key: 'variation', label: 'Typical swing (SD)' },
] as const

function Consistency({ players }: { players: Pair }) {
  return (
    <Section id="consistency" title="Consistency"
      intro={`How much recent results varied. Needs at least ${TREND_MIN_GAMES} appearances with a value in each.`}>
      <Table name="consistency" caption="Median, middle half of recent games, lowest to highest, and typical swing (standard deviation)" players={players}>
        {TREND_STATS.map((stat) => (
          <tbody key={stat} data-consistency-stat={stat}>
            <tr>
              <th scope="rowgroup" colSpan={3} className="bg-[var(--muted-bg)] px-1.5 py-1 text-left text-xs text-[var(--text-primary)] sm:px-3">{NAME[stat]}</th>
            </tr>
            <Row id={`${stat}-games`} label="Games used">
              {(side) => {
                const trend = players[side].trends[stat]
                return trend.status === 'insufficient'
                  ? <><span>—</span>{note(`Insufficient history: ${trendReason(trend)}`)}</>
                  : trend.spread.sample
              }}
            </Row>
            {MEASURES.map(({ key, label }) => (
              <Row key={key} id={`${stat}-${key}`} label={label}>
                {(side) => {
                  const trend = players[side].trends[stat]
                  if (trend.status === 'insufficient') return '—'
                  const s = trend.spread
                  return key === 'median' ? plain(s.median)
                    : key === 'typical' ? `${plain(s.q1)}–${plain(s.q3)}`
                      : key === 'observed' ? `${plain(s.min)}–${plain(s.max)}`
                        : `±${s.standardDeviation.toFixed(1)}`
                }}
              </Row>
            ))}
          </tbody>
        ))}
      </Table>
      <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Middle half is where the central half of games fell. Typical swing is the standard deviation: a smaller number means
        games sat closer to the average, which partly reflects how high that average is. It describes past games, not the
        uncertainty of an estimate.
      </p>
    </Section>
  )
}

function Projections({ players }: { players: Pair }) {
  const views = SIDES.map((side) => ({ side, player: players[side], view: players[side].projection }))
  const listed = views.flatMap(({ side, player, view }) => view.status === 'unavailable' ? [] : [{ side, player, view }])
  const published = !views.every(({ view }) => view.status === 'unavailable' && view.reason === 'not_published')
  const outdated = listed.find(({ view }) => view.outdated)
  const sameGame = listed.length === 2 && listed[0].view.game.game_id === listed[1].view.game.game_id
  const estimate = (side: Side, read: (v: (typeof listed)[number]['view']) => ReactNode) => {
    const view = players[side].projection
    return view.status === 'unavailable' ? '—' : read(view)
  }
  const stat = (c: Cell) => <Estimate value={c.value === null ? null : c.value.toFixed(1)} missing={withheldReason(c.reason)} />

  return (
    <Section id="upcoming-projections" title="Upcoming projections">
      {!listed.length ? (
        <p role="status" data-projections="none" className="card border-dashed p-3 text-sm text-[var(--text-secondary)]">
          {published ? 'No estimate is published for either player. Estimates cover only players in the listed games.' : 'No estimates are published right now.'}
        </p>
      ) : (
        <>
          <div className="mb-2 space-y-1 text-xs text-[var(--text-secondary)]">
            <p><span className="rounded border border-dashed border-[var(--border-color)] px-1.5 py-0.5 text-[10px] uppercase tracking-[0.08em]">Estimates, not results</span>{' '}
              Published {stamp(listed[0].view.publishedAt)}.</p>
            {views.filter(({ view }) => view.status === 'unavailable').map(({ player }) => (
              <p key={player.id} role="status" data-projection-missing={player.id}>No estimate is published for {player.name}.</p>
            ))}
            {listed.filter(({ view }) => view.status === 'started').map(({ player }) => (
              <p key={player.id} role="status" data-stale="started" className="text-[var(--accent-warn)]">
                {player.name}&apos;s game has already tipped off. Those are not next-game estimates.
              </p>
            ))}
            {outdated ? <p role="status" data-stale="publication" className="text-[var(--accent-warn)]">This publication may be out of date.</p> : null}
            {listed.length === 2 ? (
              <p data-projection-games={sameGame ? 'same' : 'different'} className={sameGame ? undefined : 'text-[var(--accent-warn)]'}>
                {sameGame ? 'Both estimates are for the same game.' : 'These estimates are for different games, with different opponents or dates.'}
              </p>
            ) : null}
          </div>
          <Table name="projections" caption="Published estimates for each player's listed game" players={players}>
            <tbody className="[&_tr]:border-dashed">
              <Row id="game" label="Opponent">{(side) => estimate(side, (v) => v.player.opponent)}</Row>
              <Row id="tipoff" label="Game date">{(side) => estimate(side, (v) => <span className="text-xs">{stamp(v.game.tipoff_utc)}</span>)}</Row>
              <Row id="play" label="Chance of playing">
                {(side) => estimate(side, (v) => <Estimate value={v.player.participation === null ? null : `${Math.round(v.player.participation * 100)}%`}
                  missing={withheldReason(v.player.reasons.find((r) => r.startsWith('participation')))} />)}
              </Row>
              <Row id="minutes" label="Expected minutes">{(side) => estimate(side, (v) => stat(v.player.minutes))}</Row>
              {TREND_STATS.map((key) => <Row key={key} id={key} label={NAME[key]}>{(side) => estimate(side, (v) => stat(v.player.stats[key]))}</Row>)}
              <Row id="issued" label="Issued">
                {(side) => estimate(side, (v) => <span className="text-[11px]">
                  {v.game.timing.mode === 'pregame' ? 'Before tip-off' : 'After tip-off, earlier data only'}{note(stamp(v.game.timing.issued_at_utc))}
                </span>)}
              </Row>
            </tbody>
          </Table>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Minutes, points, rebounds and assists assume the player appears and are not reduced for the chance of sitting out;
            minutes is a median. These are experimental estimates: testing was inconclusive, so no verified probability or
            accuracy figure is claimed.
          </p>
        </>
      )}
      <Link href="/forecast" prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">All predictions →</Link>
    </Section>
  )
}

/** Everything below the selectors once two different players are chosen. */
export function ComparisonView({ players, freshness }: { players: Pair; freshness?: ReactNode }) {
  return (
    <>
      <p role="note" data-sample-notice={samplesDiffer(players.a, players.b) ? 'different' : 'matched'}
        className={`mb-3 text-xs leading-relaxed ${samplesDiffer(players.a, players.b) ? 'text-[var(--accent-warn)]' : 'text-[var(--text-secondary)]'}`}>
        {samplesDiffer(players.a, players.b)
          ? `These cover different samples. ${players.a.name}: ${period(players.a)}. ${players.b.name}: ${period(players.b)}.`
          : `Both cover the same span: ${period(players.a)}.`}
      </p>
      {freshness}
      <Recent players={players} />
      <Section id="game-by-game" title="Game by game">
        <ComparisonChart a={{ name: players.a.name, games: players.a.games }} b={{ name: players.b.name, games: players.b.games }} />
      </Section>
      <Trends players={players} />
      <Consistency players={players} />
      <Projections players={players} />
    </>
  )
}
