import { TeamProjections } from '@/components/projections/TeamProjections'

export const metadata = { title: 'Season Projections' }
export const dynamic = 'force-static'

/**
 * Where the season is heading: championship chances, projected wins, how the conference
 * races have moved, team ratings, the game model's evidence and the award watchlists.
 * The full table of projected standings is on /season; observed records are on Today and Games.
 */
export default function ProjectionsPage() {
  return (
    <div>
      <header className="mb-4">
        <p className="eyebrow">League analytics</p>
        <h1 className="mt-1 text-2xl">Season Projections</h1>
        <p className="mt-2 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]">
          Estimates of how the season may finish, from repeated simulation of the remaining games. These are not results.
        </p>
      </header>
      <TeamProjections />
    </div>
  )
}
