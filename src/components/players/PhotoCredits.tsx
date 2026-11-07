import { athleteImageCredit, permittedAthleteImage, type AthleteImageAsset, type DisplayContext } from '@/lib/athleteIdentity'

/**
 * Credits for the photos shown in a roster list. Roster avatars are small and
 * decorative, so each licensed photo is credited here, beside the list, with
 * its author, licence and source page. Renders nothing when no player in the
 * list has an approved photo (today: always), so initials-only lists are
 * unchanged.
 */
export function PhotoCredits({ players, context, assets }: {
  context: DisplayContext
  players: ReadonlyArray<{ id: string; name: string }>
  /** Test seam; defaults to the verified registry. */
  assets?: readonly AthleteImageAsset[]
}) {
  const credits = players.flatMap(player => {
    const credit = athleteImageCredit(permittedAthleteImage({ provider: 'espn', id: player.id }, context, assets))
    return credit ? [{ player, credit }] : []
  })
  if (!credits.length) return null
  return (
    <p data-photo-credits className="mt-2 max-w-2xl text-[11px] leading-relaxed text-[var(--text-tertiary)]">
      Photos:{' '}
      {credits.map(({ player, credit }, i) => (
        <span key={player.id} data-photo-credit-for={player.id}>
          {player.name} by {credit.author ?? 'unknown author'},{' '}
          {credit.licenseUrl ? <a href={credit.licenseUrl} rel="license noopener" target="_blank" className="underline underline-offset-2">{credit.license}</a> : credit.license}
          {' '}(<a href={credit.sourceUrl} rel="noopener" target="_blank" className="underline underline-offset-2">source</a>){i < credits.length - 1 ? '; ' : ''}
        </span>
      ))}
      . Via Wikimedia Commons, resized.
    </p>
  )
}
