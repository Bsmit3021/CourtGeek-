import Link from 'next/link'

import { Disclosure } from '@/components/primitives/Disclosure'
import type { Cell } from '@/lib/betaForecastSchema'
import { PROJECTION_TIMING, withheldReason, type PlayerProjectionView } from '@/lib/playerProjection'

const stamp = (iso: string) =>
  `${new Date(iso).toLocaleString('en-US', { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' })} ET`

function Tile({ id, label, value, note }: { id: string; label: string; value: string | null; note: string }) {
  return (
    <div data-projection={id} className="min-w-0 rounded-md border border-dashed border-[var(--border-color)] px-2 py-1.5">
      <dt className="text-[11px] text-[var(--text-secondary)]">{label}</dt>
      <dd className="numeric text-lg leading-snug text-[var(--text-primary)]">{value ?? '—'}</dd>
      <dd className="text-[10px] leading-snug text-[var(--text-tertiary)]">{note}</dd>
    </div>
  )
}

const statTile = (id: string, label: string, cell: Cell, note: string) => (
  <Tile id={id} label={label} value={cell.value === null ? null : cell.value.toFixed(1)}
    note={cell.value === null ? withheldReason(cell.reason) : note} />
)

/**
 * The player's next-game estimates. Dashed edges and the word "estimate" keep
 * them apart from the actual results below. Minutes and the three statistics
 * are conditional on the player appearing and are not multiplied by the chance
 * of playing; minutes is a median.
 */
export function PlayerProjection({ view }: { view: PlayerProjectionView }) {
  const figures = view.status === 'unavailable' ? null : (
    <div className="text-[var(--text-secondary)]">
      <dl className="tiles [--cols:5] [--gap:0.375rem] [--tile:5.5rem]">
        <Tile id="play" label="Chance of playing"
          value={view.player.participation === null ? null : `${Math.round(view.player.participation * 100)}%`}
          note={view.player.participation === null
            ? withheldReason(view.player.reasons.find((r) => r.startsWith('participation')))
            : 'Estimated'} />
        {statTile('min', 'Expected minutes', view.player.minutes, 'Median, if playing')}
        {statTile('pts', 'Points', view.player.stats.pts, 'If playing')}
        {statTile('reb', 'Rebounds', view.player.stats.reb, 'If playing')}
        {statTile('ast', 'Assists', view.player.stats.ast, 'If playing')}
      </dl>
    </div>
  )
  return (
    <section aria-labelledby="profile-next-forecast" data-projection-status={view.status}
      className="card mb-4 border-dashed p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <h2 id="profile-next-forecast" className="text-base">{view.status === 'started' ? 'Pre-game estimates' : 'Next Game Predictions'}</h2>
        </div>
        <Link href="/forecast" prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">All predictions →</Link>
      </div>

      {view.status === 'unavailable' ? (
        <p role="status" className="text-sm text-[var(--text-secondary)]">
          {view.reason === 'not_published'
            ? 'No estimates are published right now.'
            : 'No estimate is published for this player. Estimates cover only players in the listed games.'}{' '}
          {PROJECTION_TIMING}
        </p>
      ) : (
        <>
          <p className="mb-1.5 text-xs text-[var(--text-secondary)]">
            {view.game.fixture} · {stamp(view.game.tipoff_utc)}
          </p>
          {view.status === 'started' ? (
            <p role="status" data-stale="started" className="mb-2 text-xs text-[var(--accent-warn)]">
              This game has already tipped off. Its saved estimates are not for the next game.
            </p>
          ) : null}
          {view.outdated ? (
            <p role="status" data-stale="publication" className="mb-2 text-xs text-[var(--accent-warn)]">
              Last published {stamp(view.publishedAt)}. These may be out of date.
            </p>
          ) : null}
          {view.status === 'started' ? (
            <Disclosure title="Show saved pre-game estimates">{figures}</Disclosure>
          ) : figures}
        </>
      )}
    </section>
  )
}
