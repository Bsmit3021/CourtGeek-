import { StageNotice } from '@/components/shell/StageNotice'

export const metadata = { title: 'Standings' }
export const dynamic = 'force-static'

/**
 * Conference standings. The adapter already exists and is source-backed
 * (`src/lib/standings.ts`, ESPN, all-or-nothing on 15 teams a conference);
 * what is missing is the view. Stage 5.
 */
export default function StandingsPage() {
  return (
    <StageNotice
      title="Standings"
      summary="Eastern and Western Conference tables with record, win percentage, games behind, last ten and streak, as the provider reports them."
      stage="Stage 5"
      links={[{ href: '/games', label: 'Games and matchups' }]}
    />
  )
}
