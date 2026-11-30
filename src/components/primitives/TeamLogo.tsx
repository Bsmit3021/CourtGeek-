'use client'

import { useState } from 'react'
import { cn } from '@/lib/utils'

const ESPN_MARK = /^https:\/\/a\.espncdn\.com(\/i\/teamlogos\/[\w/.-]+\.png)$/
/** Sharp at twice the largest size a mark is drawn. */
const MARK_PIXELS = 96

/**
 * ESPN publishes its marks at 500px, about 55KB each; its own resizer returns
 * the same file at the size drawn for a few KB. Any other address is left alone.
 */
export function sizedLogo(src: string): string {
  const path = ESPN_MARK.exec(src)?.[1]
  return path ? `https://a.espncdn.com/combiner/i?img=${path}&w=${MARK_PIXELS}&h=${MARK_PIXELS}` : src
}

/**
 * An official NBA team mark, seated on a light plate.
 *
 * **The plate is not decoration.** NBA logos are authored for light
 * backgrounds and several of them — Brooklyn's black-and-white mark, San
 * Antonio's black spur, Memphis's navy — go effectively invisible on this
 * site's pure-black canvas. Every product of this class (ESPN, FotMob, the
 * NBA's own site) seats club marks on a light tile for exactly this reason,
 * and the hairline ring is what separates the tile from the card beneath it.
 *
 * **A missing logo falls back to the abbreviation, never to a broken image
 * or an empty box.** A three-letter code is a real answer; a grey rectangle
 * reads as a failure the reader cannot act on.
 */
export function TeamLogo({
  logo,
  abbreviation,
  name,
  size = 24,
  className,
  decorative = false,
}: {
  logo?: string | null
  abbreviation?: string | null
  name?: string | null
  size?: number
  className?: string
  /** The team is already named beside the mark, so it adds nothing to hear. */
  decorative?: boolean
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null)
  // If the resized copy fails, the published address is tried before giving up.
  const [unsized, setUnsized] = useState<string | null>(null)
  const label = name || abbreviation || 'Team'

  if (!logo || failedSrc === logo) {
    return (
      <span
        className={cn(
          'inline-flex shrink-0 items-center justify-center rounded-sm bg-[var(--muted-bg)] font-numeric text-[var(--text-secondary)]',
          className,
        )}
        style={{ width: size, height: size, fontSize: Math.max(8, size * 0.36) }}
        aria-label={decorative ? undefined : label}
        aria-hidden={decorative || undefined}
        role={decorative ? undefined : 'img'}
      >
        {(abbreviation || '?').slice(0, 3)}
      </span>
    )
  }

  return (
    <span
      aria-hidden={decorative || undefined}
      className={cn(
        'relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-sm',
        className,
      )}
      style={{
        width: size,
        height: size,
        background: 'var(--logo-plate)',
        boxShadow: 'inset 0 0 0 1px var(--logo-plate-ring)',
      }}
    >
      {loadedSrc !== logo ? <span aria-hidden="true" className="font-numeric" style={{ color: 'var(--logo-plate-ink)', fontSize: Math.max(8, size * 0.3) }}>{(abbreviation || '?').slice(0, 3)}</span> : null}
      {/* Plain <img>: these are remote ESPN CDN assets at a fixed small size,
          and next/image's optimiser buys nothing at 24px while adding a
          serverless hop per logo on a page that renders thirty of them. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={unsized === logo ? logo : sizedLogo(logo)}
        alt={decorative ? '' : label}
        width={size}
        height={size}
        loading="lazy"
        decoding="async"
        onLoad={() => setLoadedSrc(logo)}
        onError={() => (unsized !== logo && sizedLogo(logo) !== logo ? setUnsized(logo) : setFailedSrc(logo))}
        style={{ position: 'absolute', opacity: loadedSrc === logo ? 1 : 0, width: size * 0.82, height: size * 0.82, objectFit: 'contain' }}
      />
    </span>
  )
}

/** Logo + name, the standard way a team is named in a row or a card. */
export function TeamLabel({
  logo,
  abbreviation,
  name,
  size = 20,
  showAbbreviation = false,
  className,
}: {
  logo?: string | null
  abbreviation?: string | null
  name?: string | null
  size?: number
  showAbbreviation?: boolean
  className?: string
}) {
  return (
    <span className={cn('inline-flex min-w-0 items-center gap-2', className)}>
      <TeamLogo logo={logo} abbreviation={abbreviation} name={name} size={size} decorative={!showAbbreviation} />
      <span className="min-w-0 break-words">{showAbbreviation ? abbreviation : name}</span>
    </span>
  )
}
