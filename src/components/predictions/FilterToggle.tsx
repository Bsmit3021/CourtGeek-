'use client'

/**
 * Opens the narrower filters. It counts the ones in use, so a filtered list never
 * looks like the whole list while they are closed.
 */
export function FilterToggle({ open, active, controls, onToggle }: {
  open: boolean
  active: number
  controls: string
  onToggle: () => void
}) {
  return (
    <button type="button" aria-expanded={open} aria-controls={controls} onClick={onToggle}
      className={`min-h-[44px] shrink-0 rounded-md border px-3 text-xs ${open || active ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]'}`}>
      Filters{active ? ` (${active})` : ''}
    </button>
  )
}
