/**
 * The two tabs, and what each one is allowed to contain.
 *
 * `ProjectionsTabs` renders panels it is handed; it never fetches. So the question this answers is
 * the one that matters for a page that is public and private at once: when the player panel is
 * locked, is there anything in the rendered output a reader could take?
 */
import { fireEvent, render, screen } from '@testing-library/react'

import { ProjectionsTabs } from '@/components/projections/ProjectionsTabs'
import { PlayerProjectionsLocked } from '@/components/research/PlayerProjectionsLocked'

const Players = () => <p data-testid="player-panel">Doncic 29.4 PTS</p>
const Team = () => <p data-testid="team-panel">Title odds</p>

const locked = (canSignIn = true, initial: 'players' | 'team' = 'players') =>
  render(
    <ProjectionsTabs
      access="locked"
      initial={initial}
      players={<PlayerProjectionsLocked reason={null} canSignIn={canSignIn} />}
      team={<Team />}
    />,
  )

const open = (initial: 'players' | 'team' = 'players') =>
  render(<ProjectionsTabs access="available" initial={initial} players={<Players />} team={<Team />} />)

describe('both tabs are offered', () => {
  it('names them Player Projections and Team Projections, players first', () => {
    open()
    const tabs = screen.getAllByRole('tab').map((t) => t.textContent)
    expect(tabs).toEqual(['Player Projections', 'Team Projections'])
  })

  it('opens on the player tab when there are player projections to show', () => {
    open()
    expect(screen.getByTestId('player-panel')).toBeInTheDocument()
    expect(screen.getByTestId('projections-tab-players')).toHaveAttribute('aria-selected', 'true')
  })

  it('switches to team projections without leaving the page', () => {
    open()
    fireEvent.click(screen.getByTestId('projections-tab-team'))
    expect(screen.getByTestId('team-panel')).toBeInTheDocument()
    expect(screen.queryByTestId('player-panel')).toBeNull()
  })

  it('honours ?tab=team', () => {
    open('team')
    expect(screen.getByTestId('team-panel')).toBeInTheDocument()
  })
})

describe('a reader who may not see the player projections', () => {
  it('still gets the team projections, with no estimate anywhere in the output', () => {
    const { container } = locked(true, 'team')
    expect(screen.getByTestId('team-panel')).toBeInTheDocument()
    expect(container.textContent).not.toMatch(/Doncic|PTS|REB|AST|29\.4/)
  })

  it('is shown a sign-in that goes back through the server', () => {
    locked()
    // an anchor, not a button: only the server can ask for credentials
    expect(screen.getByTestId('projections-tab-players')).toHaveAttribute('href', '?tab=players')
    expect(screen.getByTestId('players-signin')).toHaveAttribute('href', '?tab=players')
  })

  it('does not offer a sign-in that cannot succeed', () => {
    // production with no FORECAST_LAB_PASSWORD: the feature is simply not published
    locked(false)
    expect(screen.queryByTestId('players-signin')).toBeNull()
    expect(screen.getByTestId('players-locked').textContent).not.toMatch(/sign in/i)
  })

  it('says nothing about the artifact itself', () => {
    const { container } = locked()
    expect(container.textContent).not.toMatch(/warehouse|forecast_lab|sha256|games|players in/i)
  })
})
