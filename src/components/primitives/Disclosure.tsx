import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

/**
 * Closed-by-default detail a reader can ask for: Methodology, Forecast details
 * or Source information. Warnings and freshness stay outside it.
 */
export function Disclosure({ title, children, className }: { title: ReactNode; children: ReactNode; className?: string }) {
  return (
    <details className={cn('text-[11px] leading-relaxed text-[var(--text-tertiary)]', className)}>
      <summary className="min-h-[44px] cursor-pointer py-3 text-[var(--accent-info)]">{title}</summary>
      <div className="max-w-3xl space-y-2 pb-2">{children}</div>
    </details>
  )
}
