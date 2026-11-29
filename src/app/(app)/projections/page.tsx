import { TeamProjections } from '@/components/projections/TeamProjections'

export const metadata = { title: 'Projections' }
export const dynamic = 'force-static'

/**
 * Team and season projections: award watchlists, title odds, power ratings, where the season
 * finishes and the title race. Standings live on /season; the player-stat estimates live on
 * /forecast and are not repeated here.
 */
export default function ProjectionsPage() {
  return (
    <div>
      <header className="mb-5">
        <p className="eyebrow">CourtGeek</p>
        <h1 className="mt-1 text-2xl">Projections</h1>
      </header>
      <TeamProjections />
    </div>
  )
}
