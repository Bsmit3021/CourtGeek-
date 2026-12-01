'use client'

import Link from 'next/link'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { useEffect, useState } from 'react'

import { PROPS, propResult, RESULT_FILL } from '@/lib/propObservation'
import type { TrendingProp, TrendingProps as TrendingData } from '@/lib/trendingProps'

/** Same threshold as the player page's sportsbook table. */
const STALE_AFTER_MS = 3 * 3_600_000

/**
 * Up to five slate players ranked by the published rule in
 * `lib/trendingProps.ts`. Today is prebuilt, so the reader's clock decides
 * staleness and drops any entry whose game has already tipped off.
 */
export function TrendingProps({ data }: { data: TrendingData }) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => setNow(Date.now()), [])

  const entries = now === null ? data.entries : data.entries.filter((e) => Date.parse(e.commence) > now)
  const stale = now !== null && !!data.oddsGeneratedAt && now - Date.parse(data.oddsGeneratedAt) > STALE_AFTER_MS

  return (
    <aside aria-labelledby="trending-props-title" className="card p-4" data-trending-props>
      <h2 id="trending-props-title" className="text-sm">Trending Player Props</h2>
      <p className="mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Highest L10 hit rates against each player&apos;s main sportsbook line on this slate. Past games only; not a prediction.
      </p>
      {data.oddsGeneratedAt && entries.length ? (
        <p className={`mt-1 font-numeric text-[10px] ${stale ? 'text-[var(--accent-warn)]' : 'text-[var(--text-tertiary)]'}`} data-trending-stamp>
          {stale ? 'Stale · ' : ''}Lines published {new Date(data.oddsGeneratedAt).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'UTC' })} UTC
        </p>
      ) : null}
      {entries.length ? (
        <ol className="mt-3 space-y-2">
          {entries.map((entry, i) => <Entry key={entry.athleteId} entry={entry} rank={i + 1} />)}
        </ol>
      ) : (
        <p role="status" className="mt-3 text-xs text-[var(--text-secondary)]">
          No player on this slate has a widely listed sportsbook line and enough completed games to rank yet.
        </p>
      )}
    </aside>
  )
}

function Entry({ entry, rank }: { entry: TrendingProp; rank: number }) {
  const label = PROPS.find((p) => p.key === entry.prop)!.label
  return (
    <li>
      <Link href={`/players/espn/${entry.athleteId}?from=${entry.gameId}#prop-observation`} prefetch={false}
        data-trending-entry={entry.athleteId}
        className="flex min-w-0 items-center gap-3 rounded-[14px] border border-[var(--border-color)] p-3 transition-colors hover:border-[var(--border-hover)]">
        <span className="font-numeric text-[11px] text-[var(--text-tertiary)]">{rank}</span>
        <PlayerHeadshot identity={{ provider: 'espn', id: entry.athleteId }} name={entry.name} context="today-props" />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-xs font-medium text-[var(--text-primary)]">{entry.name}</span>
          <span className="block font-numeric text-[10px] text-[var(--text-tertiary)]">
            {entry.team} · {label} {entry.line} · {entry.books} books
          </span>
          <span className="block font-numeric text-[11px] text-[var(--text-primary)]" data-trending-hit>
            L10 {entry.hit.over}/{entry.hit.sample} over{entry.hit.push ? ` · ${entry.hit.push} push` : ''}
          </span>
        </span>
        <MiniBars entry={entry} />
      </Link>
    </li>
  )
}

/** Ten thin bars and the line, coloured exactly as the full prop chart. */
function MiniBars({ entry }: { entry: TrendingProp }) {
  const W = 84, H = 34
  const max = Math.max(entry.line, ...entry.values.map((v) => v ?? 0), 1) * 1.1
  const y = (v: number) => H - (v / max) * H
  const slot = W / Math.max(entry.values.length, 1)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="shrink-0" role="img"
      aria-label={`${entry.name} last ${entry.values.length} games against ${entry.line}`}>
      {entry.values.map((v, i) => {
        const result = propResult(v, entry.line)
        return v !== null && v > 0 ? (
          <rect key={i} data-result={result} x={i * slot + slot * 0.2} y={y(v)} width={slot * 0.6} height={H - y(v)} rx={1.5}
            fill={RESULT_FILL[result]} fillOpacity={0.55}>
            <title>{`${entry.dates[i]?.slice(5, 10)}: ${v}`}</title>
          </rect>
        ) : <rect key={i} data-result={result} x={i * slot + slot * 0.2} y={H - 1} width={slot * 0.6} height={1} fill="var(--border-color)" />
      })}
      <line x1={0} x2={W} y1={y(entry.line)} y2={y(entry.line)} stroke="var(--text-secondary)" strokeDasharray="2 2" />
    </svg>
  )
}
