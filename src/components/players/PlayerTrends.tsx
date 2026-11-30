import { MatchupAnchor } from '@/components/players/MatchupAnchor'
import {
  analyzeHistory,
  ROLLING_GAMES,
  signedChange,
  TREND_COLOR,
  TREND_LABEL,
  TREND_MIN_GAMES,
  TREND_STATS,
  TREND_SYMBOL,
  TREND_THRESHOLD,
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
 * Trends and consistency for one player, computed from the published games by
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
        </p>
        <div className="card mt-2 overflow-hidden">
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
        {eligible.length ? (
          <div className="card mt-2 p-3">
            <h3 className="text-xs text-[var(--text-primary)]">{ROLLING_GAMES}-game rolling average, oldest to latest</h3>
            <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,200px),1fr))] gap-3">
              {eligible.map(({ stat, trend }) => <Rolling key={stat} stat={stat} rolling={trend.rolling} />)}
            </div>
            <p className="mt-2 text-[10px] text-[var(--text-tertiary)]">Each line has its own scale.</p>
          </div>
        ) : null}
        <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          Trending up or down means the average moved by at least {TREND_THRESHOLD.pts} points, {TREND_THRESHOLD.reb} rebound
          or {TREND_THRESHOLD.ast} assist per game. Changes that size are often just ordinary game-to-game variation, and say
          nothing certain about the next game.
        </p>
      </section>

      <section id="consistency" aria-labelledby="consistency-title" className="mb-6 scroll-mt-20">
        <h2 id="consistency-title" className="text-base">Consistency</h2>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">How much recent results varied from game to game.</p>
        <div className="card mt-2 overflow-hidden">
          <table data-consistency-table>
            <caption className="sr-only">Median, middle half, lowest to highest, and standard deviation of recent games</caption>
            <thead>
              <tr>
                <th scope="col" className={cell}>Stat</th>
                <th scope="col" className={`numeric text-right ${cell}`}>Median</th>
                <th scope="col" className={`numeric text-right ${cell}`}>Middle half</th>
                <th scope="col" className={`numeric text-right ${cell}`}>Lowest–highest</th>
                <th scope="col" className={`numeric text-right ${cell}`}><abbr title="Standard deviation: typical swing from game to game" className="no-underline">SD</abbr></th>
                <th scope="col" className={`numeric text-right ${cell}`}><abbr title="Games" className="no-underline">GP</abbr></th>
              </tr>
            </thead>
            <tbody>
              {TREND_STATS.map((stat) => {
                const trend = trends[stat]
                return (
                  <tr key={stat} data-consistency-row={stat}>
                    <th scope="row" className={`${cell} py-2 font-numeric text-xs text-[var(--text-primary)]`}>{SHORT[stat]}</th>
                    {trend.status === 'insufficient' ? (
                      <td colSpan={5} className={`${cell} text-xs text-[var(--text-tertiary)]`}>Insufficient history — {trendReason(trend)}</td>
                    ) : (
                      <>
                        <td className={`numeric text-right ${cell} text-[var(--text-primary)]`}>{plain(trend.spread.median)}</td>
                        <td className={`numeric whitespace-nowrap text-right ${cell}`}>{plain(trend.spread.q1)}–{plain(trend.spread.q3)}</td>
                        <td className={`numeric whitespace-nowrap text-right ${cell}`}>{plain(trend.spread.min)}–{plain(trend.spread.max)}</td>
                        <td className={`numeric text-right ${cell}`}>{one(trend.spread.standardDeviation)}</td>
                        <td className={`numeric text-right ${cell}`}>{trend.spread.sample}</td>
                      </>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {eligible.length ? (
          <ul data-typical-ranges className="mt-2 space-y-0.5 text-xs text-[var(--text-secondary)]">
            {eligible.map(({ stat, trend }) => (
              <li key={stat}>
                {NAME[stat]}: the middle half of {trend.spread.sample} games ran from {plain(trend.spread.q1)} to {plain(trend.spread.q3)}
                {' '}(width {plain(trend.spread.iqr)}).
              </li>
            ))}
          </ul>
        ) : null}
        <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          This describes games already played, not the uncertainty of a prediction. No single consistency score is given.
        </p>
      </section>
    </>
  )
}
