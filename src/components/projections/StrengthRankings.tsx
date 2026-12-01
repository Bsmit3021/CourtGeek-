import Link from 'next/link'

import { TeamLogo } from '@/components/primitives/TeamLogo'
import type { PowerRating } from '@/lib/artifacts'

/** Teams in the published strength order. The rating behind the order is not shown. */
export function StrengthRankings({ teams, ariaLabel }: { teams: PowerRating[]; ariaLabel: string }) {
  return (
    <ol aria-label={ariaLabel} className="card divide-y divide-[var(--border-color)] overflow-hidden">
      {teams.map((team) => (
        <li key={team.team_id}>
          <Link href={`/teams/${team.abbreviation}`} prefetch={false}
            className="flex min-h-[44px] flex-wrap items-center gap-2.5 px-3 py-2 transition-colors hover:bg-[var(--card-hover)]">
            <span className="numeric w-8 shrink-0 text-xs text-[var(--text-secondary)]">#{team.rank}</span>
            <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={22} decorative />
            <span className="min-w-0 flex-1 break-words text-xs text-[var(--text-primary)]">{team.name}</span>
            {team.conference ? <span className="text-[10px] text-[var(--text-tertiary)]">{team.conference.replace(' Conference', '')}</span> : null}
          </Link>
        </li>
      ))}
    </ol>
  )
}
