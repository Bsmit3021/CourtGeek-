'use client'

import { useEffect } from 'react'

/**
 * Honors a section hash on the profile (`#opponent-matchup`,
 * `#performance-trends`). This route streams behind `loading.tsx`, and in
 * testing the browser left the page at the top without this. The offset stays
 * in CSS (`scroll-mt-20`).
 * Carries no data.
 */
export function MatchupAnchor({ id }: { id: string }) {
  useEffect(() => {
    if (window.location.hash === `#${id}`) document.getElementById(id)?.scrollIntoView({ behavior: 'auto' })
  }, [id])
  return null
}
