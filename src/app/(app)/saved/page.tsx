import { StageNotice } from '@/components/shell/StageNotice'

export const metadata = { title: 'Saved' }
export const dynamic = 'force-static'

/**
 * The watchlist. Browser-local, keyed by game, player and market. Stage 6.
 */
export default function SavedPage() {
  return (
    <StageNotice
      title="Saved"
      summary="Players and prop markets you bookmark, kept in this browser, with the matchup, the posted line and a clear notice when a saved record leaves the current publication."
      stage="Stage 6"
      links={[{ href: '/', label: 'Today’s player props' }]}
    />
  )
}
