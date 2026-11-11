import verifiedAthleteImages from '@/data/athleteImages.json'

/** Provider IDs are opaque strings. Equal numbers from different providers are different people. */
export type AthleteProvider = 'espn' | 'nba'
export interface AthleteIdentity {
  provider: AthleteProvider
  id: string
}

export function providerId(value: unknown): string | null {
  if (typeof value === 'number' && !Number.isSafeInteger(value)) return null
  const id = typeof value === 'string' || typeof value === 'number' ? String(value) : ''
  return /^[1-9]\d{0,15}$/.test(id) ? id : null
}

export function sameAthlete(a: AthleteIdentity, b: AthleteIdentity): boolean {
  return a.provider === b.provider && a.id === b.id
}

export function playerGameHref(identity: AthleteIdentity, gameId: string, teamId: string): string | null {
  if (identity.provider !== 'espn' || !providerId(identity.id) || !providerId(gameId) || !providerId(teamId)) return null
  return `/players/espn/${identity.id}?game=${gameId}&team=${teamId}`
}

/** Credit a licence requires, shown beside the photo. */
export interface AthleteImageAttribution {
  author: string | null
  license: string
  licenseUrl: string | null
  sourceUrl: string
}

/** Availability on a provider's CDN is not a permission record. */
/**
 * Where a photo may appear. Each is approved separately on the photo's final
 * publication record. `player-profile`, `mvp-watchlist` and `today-props`
 * sit beside sportsbook lines and prop history, so roster approval never
 * implies them. `award-watchlist` is the Projections page's award lists.
 */
export const DISPLAY_CONTEXTS = ['team-roster', 'game-roster', 'player-profile', 'mvp-watchlist', 'today-props', 'award-watchlist'] as const
export type DisplayContext = typeof DISPLAY_CONTEXTS[number]

export interface AthleteImageAsset {
  provider: AthleteProvider
  subject: AthleteIdentity
  src: string
  provenance: { sourceUrl: string; verifiedAt: string }
  permission: {
    status: 'permitted' | 'unverified' | 'denied'
    basis: string | null
    reference: string | null
    verifiedAt: string | null
  }
  /** The approved places this photo may render; absent or empty = nowhere. */
  displayContexts?: readonly DisplayContext[]
  /** Required for registry photos: the licence's credit, kept with the asset. */
  attribution?: AthleteImageAttribution
}

// Written only by `discover_headshots install-approved`, from photos a named
// reviewer approved for copyright, likeness and use. Empty until then; every
// entry still has to pass `permittedAthleteImage` below.
// A registry photo without its licence credit is never shown.
export const VERIFIED_ATHLETE_IMAGES: readonly AthleteImageAsset[] =
  (verifiedAthleteImages as AthleteImageAsset[]).filter((asset) => athleteImageCredit(asset))

export function permittedAthleteImage(
  identity: AthleteIdentity,
  context: DisplayContext,
  assets: readonly AthleteImageAsset[] = VERIFIED_ATHLETE_IMAGES,
): AthleteImageAsset | null {
  return assets.find(asset =>
    !!asset.displayContexts?.includes(context) &&
    sameAthlete(asset.subject, identity) && asset.provider === identity.provider &&
    providerId(identity.id) && /^\/athletes\/[a-zA-Z0-9/_-]+\.(png|jpe?g|webp)$/.test(asset.src) &&
    /^https:\/\//.test(asset.provenance.sourceUrl) &&
    Number.isFinite(Date.parse(asset.provenance.verifiedAt)) &&
    asset.permission.status === 'permitted' && !!asset.permission.basis?.trim() &&
    !!asset.permission.reference?.trim() &&
    !!asset.permission.verifiedAt && Number.isFinite(Date.parse(asset.permission.verifiedAt)),
  ) ?? null
}

/** The credit to show for a registry photo, or null when it carries none. */
export function athleteImageCredit(asset: AthleteImageAsset | null): AthleteImageAttribution | null {
  const a = asset?.attribution
  return a && a.license?.trim() && /^https:\/\//.test(a.sourceUrl) ? a : null
}
