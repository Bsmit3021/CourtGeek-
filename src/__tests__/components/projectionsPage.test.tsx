import { render, screen } from '@testing-library/react'
import { TeamProjections } from '@/components/projections/TeamProjections'
import { AWARDS } from '@/components/projections/AwardWatchlists'
import { getPowerRatings } from '@/lib/artifacts'

test('MVP leads, then five award sections with honest empty states and no odds', () => {
  const view = render(<TeamProjections />)
  // the h1 now belongs to the tab shell; this is the team panel itself
  expect(view.container.querySelector('#home-mvp')).toBeInTheDocument()
  for (const award of AWARDS) {
    const card = view.container.querySelector(`[data-award="${award.id}"]`)!
    expect(card).toHaveTextContent(award.name)
    expect(card).toHaveTextContent('No verified contender list published.')
    expect(card.textContent).not.toMatch(/\\d+(\\.\\d)?%/)
  }
  expect(AWARDS.map(a => a.name)).toEqual(['Rookie of the Year', 'Defensive Player of the Year', 'Most Improved Player', 'Sixth Man of the Year', 'Clutch Player of the Year'])
  expect(screen.getByRole('heading', { name: 'Projected wins' })).toBeInTheDocument()
})

test('chances come before the award watchlists, with links to every section and the full table', () => {
  const view = render(<TeamProjections />)
  const championship = view.container.querySelector('#championship')!
  const awards = view.container.querySelector('#awards')!
  expect(championship.compareDocumentPosition(awards) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(championship).toHaveTextContent(/Playoffs \d+%/)
  for (const link of screen.getByRole('navigation', { name: 'Projection sections' }).querySelectorAll('a')) {
    expect(view.container.querySelector(link.getAttribute('href')!)).not.toBeNull()
  }
  expect(screen.getByRole('link', { name: /projected standings and playoff chances/ })).toHaveAttribute('href', '/season#projected-standings')
  expect(view.container.querySelector('#evidence')).toHaveTextContent('betting market was more accurate')
  expect(view.container.querySelector('#evidence')).toHaveTextContent('They do not test the season simulation.')
  expect(view.container.textContent).not.toMatch(/\bbeta\b/i)
})

test('strength shows as an order without ratings, and technical detail starts closed', () => {
  const view = render(<TeamProjections />)
  const list = screen.getByRole('list', { name: /^Team strength rankings/ })
  const teams = getPowerRatings()!.teams.slice(0, 8)
  expect(Array.from(list.querySelectorAll('li')).map((li) => li.querySelector('a')!.getAttribute('href')))
    .toEqual(teams.map((team) => `/teams/${team.abbreviation}`))
  for (const team of teams) expect(list.textContent).not.toContain(String(Math.round(team.elo)))
  for (const selector of ['[data-simulations]', '#conference-race', '[data-evidence-detail]']) {
    const node = view.container.querySelector(selector)!
    expect((node.closest('details') as HTMLDetailsElement).open).toBe(false)
  }
  // Last on the page: after the awards, and no longer in the section links.
  const history = view.container.querySelector('#conference-race')!
  expect(view.container.querySelector('#awards')!.compareDocumentPosition(history) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(view.container.querySelector('a[href="#conference-race"]')).toBeNull()
  expect(screen.getByText(/Model version/).closest('details')!.open).toBe(false)
  expect(view.container.querySelector('#evidence p')!.closest('details')).toBeNull()
})
