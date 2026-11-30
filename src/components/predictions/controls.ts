export const control = 'min-h-[44px] w-full min-w-0 rounded-md border border-[var(--border-color)] bg-[var(--input-bg)] px-3 text-xs text-[var(--text-primary)] hover:border-[var(--border-hover)]'
export const choice = (active: boolean) =>
  `min-h-[44px] rounded-md border px-3 text-xs ${active ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]'}`
export const check = 'inline-flex min-h-[44px] items-center gap-2 text-xs text-[var(--text-secondary)]'
export const more = `${control} mt-3`
