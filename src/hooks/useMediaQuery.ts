'use client'

import { useEffect, useState } from 'react'

/**
 * Whether a media query matches, tracked after mount. The server and the first
 * client render use `fallback`, so hydration never disagrees; layout itself is
 * decided in CSS and does not wait for this.
 */
export function useMediaQuery(query: string, fallback: boolean): boolean {
  const [matches, setMatches] = useState(fallback)
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const list = window.matchMedia(query)
    const update = () => setMatches(list.matches)
    update()
    list.addEventListener('change', update)
    return () => list.removeEventListener('change', update)
  }, [query])
  return matches
}
