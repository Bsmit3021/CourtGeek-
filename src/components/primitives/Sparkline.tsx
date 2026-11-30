/**
 * One bar per game, oldest first, in neutral ink: the recent window solid, the
 * window before it quieter, and a game left out of the comparison faintest. The
 * label is the text equivalent and lists every value.
 */
export function Sparkline({ values, window, label, width = 84, height = 28 }: {
  values: number[]
  window: number
  label: string
  width?: number
  height?: number
}) {
  const max = Math.max(...values, 1)
  const slot = width / Math.max(values.length, 1)
  const recentFrom = values.length - window
  const previousFrom = values.length - 2 * window
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label} className="max-w-full shrink-0">
      {values.map((value, index) => {
        const bar = value === 0 ? 1 : Math.max(2, (value / max) * height)
        const period = index >= recentFrom ? 'recent' : index >= previousFrom ? 'previous' : 'omitted'
        return (
          <rect key={index} data-period={period} x={index * slot + slot * 0.15} y={height - bar} width={slot * 0.7} height={bar}
            fill={period === 'recent' ? 'var(--text-primary)' : 'var(--viz-recent)'}
            fillOpacity={period === 'recent' ? 1 : period === 'previous' ? 0.6 : 0.25} />
        )
      })}
    </svg>
  )
}
