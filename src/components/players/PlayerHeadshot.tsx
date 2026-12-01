'use client'

import { useState } from 'react'
import { permittedAthleteImage, providerId, type AthleteIdentity, type AthleteImageAsset, type DisplayContext } from '@/lib/athleteIdentity'

/** Build a headshot URL only in the matching provider's ID namespace. */
export function espnHeadshotUrl(identity: AthleteIdentity): string | null {
  const id = identity.provider === 'espn' ? providerId(identity.id) : null
  return id ? `https://a.espncdn.com/i/headshots/nba/players/full/${id}.png` : null
}

const SIZES = {
  sm: { box: 'h-11 w-11 rounded-md text-sm sm:h-14 sm:w-14', px: 56 },
  lg: { box: 'h-16 w-16 rounded-md text-lg sm:h-20 sm:w-20 sm:text-xl', px: 80 },
  portrait: { box: 'aspect-[4/3] w-full rounded-sm text-2xl', px: 240 },
} as const

export function initialsOf(name: string | null): string {
  return name?.trim().split(/\s+/).filter(Boolean).map(part => Array.from(part)[0]).filter(Boolean).slice(0, 2).join('').toUpperCase() || '—'
}

/** Prefer a registered local photo, otherwise load the public ESPN headshot.
 * Unknown identities and failed requests retain the same-size initials fallback.
 * The image is decorative because the player name is visible beside it.
 */
export function PlayerHeadshot({ identity, name, context, size = 'sm', jersey = null, asset = null }: {
  identity: AthleteIdentity
  context: DisplayContext | null
  name: string | null
  size?: keyof typeof SIZES
  jersey?: string | null
  asset?: AthleteImageAsset | null
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const permitted = context ? permittedAthleteImage(identity, context, asset ? [asset] : undefined) : null
  const src = permitted?.src ?? (name?.trim() ? espnHeadshotUrl(identity) : null)
  const { box, px } = SIZES[size]
  const showImage = src !== null && failedSrc !== src
  return (
    <div aria-hidden="true" data-headshot={showImage ? 'image' : 'initials'}
      className={`relative flex shrink-0 items-center justify-center overflow-hidden border border-[var(--border-color)] bg-[var(--muted-bg)] ${box}`}>
      {showImage ? (
        // The provider CDN serves the image directly; avoid an extra image proxy.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" width={px} height={size === 'portrait' ? 180 : px} loading={size === 'lg' ? 'eager' : 'lazy'} decoding="async"
          className={`h-full w-full object-top ${permitted || size !== 'portrait' ? 'object-cover' : 'object-contain'}`} onError={() => setFailedSrc(src)} />
      ) : <span className="font-numeric font-semibold text-[var(--text-secondary)]">{initialsOf(name)}</span>}
      {jersey && size === 'lg' ? <span className="absolute bottom-0 right-0 border-l border-t border-[var(--border-hover)] bg-[var(--card-bg)] px-2 py-1 font-numeric text-xs">#{jersey}</span> : null}
    </div>
  )
}
