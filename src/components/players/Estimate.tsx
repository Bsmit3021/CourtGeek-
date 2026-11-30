import type { ReactNode } from 'react'

/** The smaller second line under a figure. */
export const note = (text: ReactNode) => <span className="block text-[10px] leading-snug text-[var(--text-tertiary)]">{text}</span>

/** One published estimate, or a dash and the reason it is withheld. */
export function Estimate({ value, missing }: { value: string | null; missing: string }) {
  return value === null
    ? <><span>—</span>{note(missing)}</>
    : <span className="text-[var(--text-primary)]">{value}</span>
}
