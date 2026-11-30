import type { Side } from '@/lib/compareParams'

/** Series colours for the two sides, each paired with its own shape. */
export const SIDE_COLOR: Record<Side, string> = { a: 'var(--viz-cat-2)', b: 'var(--viz-cat-3)' }

export function SideMark({ side }: { side: Side }) {
  return (
    <svg aria-hidden="true" data-side-mark={side} width={10} height={10} viewBox="0 0 10 10" className="inline-block shrink-0">
      {side === 'a'
        ? <circle cx={5} cy={5} r={4.5} fill={SIDE_COLOR.a} />
        : <rect x={1} y={1} width={8} height={8} fill={SIDE_COLOR.b} />}
    </svg>
  )
}
