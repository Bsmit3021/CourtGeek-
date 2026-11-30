'use client'

import Link from 'next/link'
import { useState, type ComponentProps } from 'react'

/**
 * A navigation link that fetches its page only once a reader reaches for it
 * (pointer, keyboard focus or touch). By default every link on screen fetches
 * its whole page, which for the nav meant downloading most of the site on every
 * visit.
 */
export function IntentLink({ onMouseEnter, onFocus, onTouchStart, ...props }: ComponentProps<typeof Link>) {
  const [wanted, setWanted] = useState(false)
  return (
    <Link {...props} prefetch={wanted ? null : false}
      onMouseEnter={(event) => { setWanted(true); onMouseEnter?.(event) }}
      onFocus={(event) => { setWanted(true); onFocus?.(event) }}
      onTouchStart={(event) => { setWanted(true); onTouchStart?.(event) }} />
  )
}
