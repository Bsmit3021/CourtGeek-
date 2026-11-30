'use client'

import Link from 'next/link'
import { useState } from 'react'

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { Sparkline } from '@/components/primitives/Sparkline'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { TREND_LABEL,
  signedChange,
  TREND_COLOR,
  TREND_MIN_GAMES,
  TREND_STATS,
  TREND_SYMBOL,
  TREND_RULE_TEXT,
  type TrendStat,
} from '@/lib/playerTrends'
import type { TrendingByStat, TrendingPlayer } from '@/lib/trendingPlayers'
import { cn } from '@/lib/utils'

const NAME: Record<TrendStat, string> = { pts: 'Points', reb: 'Rebounds', ast: 'Assists' }
const UNIT: Record<TrendStat, string> = { pts: 'points', reb: 'rebounds', ast: 'assists' }
const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'numeric', day: 'numeric', timeZone: 'America/New_York' })

/**
 * Who on this date's teams has moved most between two equal runs of recent
 * appearances. History only: no sportsbook line and no prediction.
 */
export function TrendingPlayers({ data, teamNames, teamLogos, published, through }: {
  data: TrendingByStat
  teamNames: Record<string, string>
  teamLogos: Record<string, string | null>
  /** When the history was published, already formatted; null when unpublished. */
  published: string | null
  /** The latest game date in the history, already formatted. */
  through: string | null
}) {
  const [stat, setStat] = useState<TrendStat>('pts')
  const view = data[stat]

  const list = (direction: 'improving' | 'declining') => {
    const rows = view[direction]
    const total = view.counts[direction]
    const title = TREND_LABEL[direction]
    return (
      <div className="min-w-0">
        <h3 className="mb-1.5 flex items-baseline gap-1.5 text-sm">
          <span aria-hidden="true" className="text-[10px]" style={{ color: TREND_COLOR[direction] }}>{TREND_SYMBOL[direction]}</span>
          {title}
          <span className="font-numeric text-[10px] text-[var(--text-tertiary)]">
            {total > rows.length ? `top ${rows.length} of ${total}` : `${total}`}
          </span>
        </h3>
        {rows.length ? (
          <ol data-trending-list={direction} className="card divide-y divide-[var(--border-color)] overflow-hidden">
            {rows.map((player) => (
              <Row key={player.athleteId} player={player} stat={stat} direction={direction} teamNames={teamNames} teamLogos={teamLogos} />
            ))}
          </ol>
        ) : (
          <p data-trending-empty={direction} className="card p-3 text-xs text-[var(--text-secondary)]">
            No eligible player on these teams is {title.toLowerCase()} in {UNIT[stat]}.
          </p>
        )}
      </div>
    )
  }

  return (
    <section aria-labelledby="trending-players-title" data-trending-players className="mb-5 min-w-0">
      <h2 id="trending-players-title" className="text-base">Trending players</h2>
      <p className="mt-0.5 text-[11px] leading-relaxed text-[var(--text-secondary)]">
        On this date&apos;s teams: each player&apos;s latest games against the equal run before them, from up to 20. Past games,
        not predictions. Only players who qualify are listed.
      </p>
      <details data-trending-rule className="text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        <summary className="min-h-[44px] cursor-pointer py-3 text-xs text-[var(--accent-info)]">How these are chosen</summary>
        <p className="pb-2">{TREND_RULE_TEXT}</p>
      </details>
      <div role="group" aria-label="Trending statistic" className="mt-2 flex flex-wrap gap-1 [&>*]:flex-auto sm:[&>*]:flex-none">
        {TREND_STATS.map((key) => (
          <button key={key} type="button" aria-pressed={stat === key} onClick={() => setStat(key)}
            className={cn('min-h-[44px] rounded-md border px-4 text-xs',
              stat === key ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>
            {NAME[key]}
          </button>
        ))}
      </div>

      <p data-trending-population role="status" className="my-2 text-[11px] text-[var(--text-tertiary)]">
        {view.eligible} of {view.listed} roster-listed players qualify (at least {TREND_MIN_GAMES} appearances with every value):
        {' '}{view.counts.improving} trending up, {view.counts.stable} with no clear trend, {view.counts.declining} trending down.
      </p>

      {view.eligible ? (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,270px),1fr))] gap-3">
          {list('improving')}
          {list('declining')}
        </div>
      ) : (
        <p data-trending-insufficient className="card p-3 text-xs text-[var(--text-secondary)]">
          Not enough history yet: no player on these teams has {TREND_MIN_GAMES} complete appearances.
        </p>
      )}

      <p data-trending-freshness className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        {published ? `Player history published ${published}${through ? `, with games through ${through}` : ''}.` : 'Player history is not published.'}
        {' '}Solid bars are the latest window. A listing does not mean a player will play.
      </p>
    </section>
  )
}

function Row({ player, stat, direction, teamNames, teamLogos }: {
  player: TrendingPlayer
  stat: TrendStat
  direction: 'improving' | 'declining'
  teamNames: Record<string, string>
  teamLogos: Record<string, string | null>
}) {
  const recent = player.recentAverage.toFixed(1)
  const previous = player.previousAverage.toFixed(1)
  return (
    <li data-trending-player={player.athleteId}>
      <Link href={`/players/espn/${player.athleteId}#performance-trends`} prefetch={false}
        className="flex min-w-0 flex-wrap items-center gap-2 p-2 hover:bg-[var(--card-hover)] focus-visible:-outline-offset-2">
        <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
        <span className="min-w-0 flex-1 basis-[7rem]">
          <span className="block break-words text-[13px] font-medium leading-snug text-[var(--text-primary)]">{player.name}</span>
          <span className="flex items-center gap-1 font-numeric text-[10px] text-[var(--text-tertiary)]">
            <span aria-hidden="true" className="shrink-0"><TeamLogo logo={teamLogos[player.team] ?? null} abbreviation={player.team} name={teamNames[player.team] ?? player.team} size={14} /></span>
            <span><abbr title={teamNames[player.team] ?? player.team} className="no-underline">{player.team}</abbr> · last {shortDate(player.lastPlayed)}</span>
          </span>
          <span className="block font-numeric text-[10px] leading-snug text-[var(--text-secondary)]">
            Latest {recent} · before {previous} · {player.window} games each
          </span>
        </span>
        <span className="ml-auto flex w-[84px] shrink-0 flex-col items-end gap-1">
          <span data-trend-change className="numeric whitespace-nowrap text-sm text-[var(--text-primary)]">
            <span aria-hidden="true" className="mr-1 text-[10px]" style={{ color: TREND_COLOR[direction] }}>{TREND_SYMBOL[direction]}</span>
            {signedChange(player.change)}
          </span>
          <Sparkline values={player.values} window={player.window}
            label={`${NAME[stat]} by game, oldest first: ${player.values.join(', ')}`} />
        </span>
      </Link>
    </li>
  )
}
