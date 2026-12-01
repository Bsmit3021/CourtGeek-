import { MatchupAnchor } from '@/components/players/MatchupAnchor'
import {
  analyzeHistory,
  ROLLING_GAMES,
  signedChange,
  TREND_COLOR,
  TREND_LABEL,
  TREND_MIN_GAMES,
  TREND_RULE_TEXT,
  TREND_STATS,
  TREND_SYMBOL,
  type StatTrend,
  type TrendClass,
  type TrendGame,
  type TrendStat,
} from '@/lib/playerTrends'

const NAME: Record<TrendStat, string> = { pts: 'Points', reb: 'Rebounds', ast: 'Assists' }
const SHORT: Record<TrendStat, string> = { pts: 'PTS', reb: 'REB', ast: 'AST' }
const one = (value: number) => value.toFixed(1)
/** Whole numbers stay whole; an interpolated quartile shows one decimal. */
export const plain = (value: number) => (Number.isInteger(value) ? String(value) : value.toFixed(1))
const cell = 'px-1 sm:px-3'

export function TrendBadge({ status }: { status: TrendClass }) {
  return (
    <span data-trend={status} className="inline-flex items-center gap-1 whitespace-nowrap text-xs text-[var(--text-primary)]">
      <span aria-hidden="true" className="text-[10px]" style={{ color: TREND_COLOR[status] }}>{TREND_SYMBOL[status]}</span>
      {TREND_LABEL[status]}
    </span>
  )
}

export function trendReason(trend: Extract<StatTrend, { status: 'insufficient' }>): string {
  return trend.reason === 'too_few_games'
    ? `needs ${TREND_MIN_GAMES} completed appearances, has ${trend.games}`
    : `${trend.missing} of the latest ${trend.games} appearances ${trend.missing === 1 ? 'lacks' : 'lack'} a value`
}

/** A line of 5-game averages. The caption says the same thing in words. */
function Rolling({ stat, rolling }: { stat: TrendStat; rolling: number[] }) {
  const W = 200, H = 44
  const low = Math.min(...rolling), high = Math.max(...rolling)
  const x = (i: number) => (rolling.length === 1 ? W / 2 : 2 + (i / (rolling.length - 1)) * (W - 4))
  const y = (v: number) => (high === low ? H / 2 : H - 3 - ((v - low) / (high - low)) * (H - 6))
  const words = `${NAME[stat]}, ${ROLLING_GAMES}-game average: from ${one(rolling[0])} to ${one(rolling[rolling.length - 1])}, between ${one(low)} and ${one(high)}`
  return (
    <figure data-rolling={stat} className="min-w-0">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={words} className="h-11 w-full">
        <polyline points={rolling.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke="var(--text-primary)"
          strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption className="mt-1 text-[11px] leading-snug text-[var(--text-tertiary)]">
        <span className="text-[var(--text-secondary)]">{NAME[stat]}</span>{' '}
        {one(rolling[0])} → {one(rolling[rolling.length - 1])} · low {one(low)}, high {one(high)}
      </figcaption>
    </figure>
  )
}

/**
 * Performance trends for one player, computed from the published games by
 * `lib/playerTrends`. All of it describes games already played.
 */
export function PlayerTrends({ games }: { games: ReadonlyArray<TrendGame> }) {
  const trends = analyzeHistory(games)
  const eligible = TREND_STATS.flatMap((stat) => {
    const trend = trends[stat]
    return trend.status === 'insufficient' ? [] : [{ stat, trend }]
  })
  const first = eligible[0]?.trend

  return (
    <>
      <section id="performance-trends" aria-labelledby="performance-trends-title" className="mb-6 scroll-mt-20">
        {/* Trending Players links here; the route streams, so the hash needs help. */}
        <MatchupAnchor id="performance-trends" />
        <h2 id="performance-trends-title" className="text-base">Performance trends</h2>
        <p data-trend-period className="mt-1 text-xs text-[var(--text-secondary)]">
          {first
            ? `Latest ${first.window} appearances against the ${first.window} before them, from the latest ${first.games}.${first.omittedOldest ? ' The oldest of those is left out so both windows are equal.' : ''}`
            : `Compares two equal runs of recent appearances. At least ${TREND_MIN_GAMES} complete appearances are needed.`}
          {' '}Past games, not predictions.
        </p>
        {/* Scrolls, never clips, when a reader widens the text. */}
        <div className="card mt-2 overflow-x-auto" role="region" aria-label="Performance trends table" tabIndex={0}>
          <table data-trend-table>
            <caption className="sr-only">Change in per-game average between two equal windows</caption>
            <thead>
              <tr>
                <th scope="col" className={cell}>Stat</th>
                <th scope="col" className={cell}>Trend</th>
                <th scope="col" className={`numeric text-right ${cell}`}>Change</th>
                <th scope="col" className={`numeric text-right ${cell}`}>{first ? `Last ${first.window}` : 'Latest'}</th>
                <th scope="col" className={`numeric text-right ${cell}`}>{first ? `Prior ${first.window}` : 'Previous'}</th>
              </tr>
            </thead>
            <tbody>
              {TREND_STATS.map((stat) => {
                const trend = trends[stat]
                return (
                  <tr key={stat} data-trend-row={stat}>
                    <th scope="row" className={`${cell} py-2 font-numeric text-xs text-[var(--text-primary)]`}>
                      <abbr title={NAME[stat]} className="no-underline">{SHORT[stat]}</abbr>
                    </th>
                    {trend.status === 'insufficient' ? (
                      <td colSpan={4} className={`${cell} text-xs text-[var(--text-secondary)]`}>
                        <TrendBadge status="insufficient" /> <span className="text-[var(--text-tertiary)]">— {trendReason(trend)}</span>
                      </td>
                    ) : (
                      <>
                        <td className={cell}><TrendBadge status={trend.status} /></td>
                        <td className={`numeric text-right ${cell} text-[var(--text-primary)]`}>{signedChange(trend.change)}</td>
                        <td className={`numeric text-right ${cell}`}>{one(trend.recentAverage)}</td>
                        <td className={`numeric text-right ${cell}`}>{one(trend.previousAverage)}</td>
                      </>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <details data-trend-detail className="text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          <summary className="min-h-[44px] cursor-pointer py-3 text-xs text-[var(--accent-info)]">
            {eligible.length ? 'Rolling averages and how trends are decided' : 'How trends are decided'}
          </summary>
          {eligible.length ? (
            <div className="card mb-2 p-3">
              <h3 className="text-xs text-[var(--text-primary)]">{ROLLING_GAMES}-game rolling average, oldest to latest</h3>
              <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,200px),1fr))] gap-3">
                {eligible.map(({ stat, trend }) => <Rolling key={stat} stat={stat} rolling={trend.rolling} />)}
              </div>
              <p className="mt-2 text-[10px]">Each line has its own scale.</p>
            </div>
          ) : null}
          <p className="pb-2">{TREND_RULE_TEXT}</p>
        </details>
      </section>
    </>
  )
}
