'use client'

import { useState } from 'react'
import { permittedAthleteImage, type AthleteIdentity, type AthleteImageAsset, type DisplayContext } from '@/lib/athleteIdentity'

/**
 * One player avatar for profiles and roster lists.
 *
 * **Initials by default.** A photo renders only for an `AthleteImageAsset`
 * that passes `permittedAthleteImage`: the same ESPN athlete id, a local
 * `/athletes/...` file, provenance, a recorded permission, and approval for
 * this display `context`. No CDN URL is
 * built from an id and nothing is matched by name, so with today's empty
 * registry every avatar is initials. A licensed headshot is added by
 * recording its asset and permission, not by changing this component.
 *
 * A photo that fails to load falls back to the same initials. The avatar is
 * decorative (`alt=""`, `aria-hidden`) because the player's name is always
 * visible beside it.
 */
const SIZES = {
  sm: { box: 'h-9 w-9 rounded-full text-xs', px: 36 },
  lg: { box: 'h-12 w-12 rounded-md text-lg sm:h-14 sm:w-14 sm:text-xl', px: 128 },
} as const

export function initialsOf(name: string | null): string {
  return name?.trim().split(/\s+/).filter(Boolean).map(part => Array.from(part)[0]).filter(Boolean).slice(0, 2).join('').toUpperCase() || '—'
}

export function PlayerHeadshot({ identity, name, context, size = 'sm', jersey = null, asset = null }: {
  identity: AthleteIdentity
  /**
   * Where this avatar renders; a photo shows only if approved for it. Null for
   * a surface no approval names, which always shows initials.
   */
  context: DisplayContext | null
  name: string | null
  size?: keyof typeof SIZES
  jersey?: string | null
  /** A verified, permitted asset for this exact athlete; anything else is ignored. */
  asset?: AthleteImageAsset | null
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  // An explicit asset is checked alone; otherwise the verified registry.
  const permitted = context ? permittedAthleteImage(identity, context, asset ? [asset] : undefined) : null
  const { box, px } = SIZES[size]
  const showImage = !!permitted && failedSrc !== permitted.src
  return (
    <div aria-hidden="true" data-headshot={showImage ? 'image' : 'initials'}
      className={`relative flex shrink-0 items-center justify-center overflow-hidden border border-[var(--border-color)] bg-[var(--muted-bg)] ${box}`}>
      {showImage ? (
        // Permission and subject checked above; no CDN URLs are synthesized.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={permitted.src} alt="" width={px} height={px} loading={size === 'sm' ? 'lazy' : 'eager'} decoding="async"
          className="h-full w-full object-cover" onError={() => setFailedSrc(permitted.src)} />
      ) : <span className="font-numeric font-semibold text-[var(--text-secondary)]">{initialsOf(name)}</span>}
      {jersey && size === 'lg' ? <span className="absolute bottom-0 right-0 border-l border-t border-[var(--border-hover)] bg-[var(--card-bg)] px-2 py-1 font-numeric text-xs">#{jersey}</span> : null}
    </div>
  )
}
