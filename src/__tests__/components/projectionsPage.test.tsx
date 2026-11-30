import { render, screen } from '@testing-library/react'
import { TeamProjections } from '@/components/projections/TeamProjections'
import { AWARDS } from '@/components/projections/AwardWatchlists'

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
