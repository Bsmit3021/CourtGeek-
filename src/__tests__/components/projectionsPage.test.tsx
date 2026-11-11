import { render, screen } from '@testing-library/react'
import ProjectionsPage from '@/app/(app)/projections/page'
import { AWARDS } from '@/components/projections/AwardWatchlists'

test('MVP leads, then five award sections with honest empty states and no odds', () => {
  const view = render(<ProjectionsPage />)
  expect(screen.getByRole('heading', { level: 1, name: 'Projections' })).toBeInTheDocument()
  expect(view.container.querySelector('#home-mvp')).toBeInTheDocument()
  for (const award of AWARDS) {
    const card = view.container.querySelector(`[data-award="${award.id}"]`)!
    expect(card).toHaveTextContent(award.name)
    expect(card).toHaveTextContent('No verified contender list published.')
    expect(card.textContent).not.toMatch(/\\d+(\\.\\d)?%/)
  }
  expect(AWARDS.map(a => a.name)).toEqual(['Rookie of the Year', 'Defensive Player of the Year', 'Most Improved Player', 'Sixth Man of the Year', 'Clutch Player of the Year'])
  expect(screen.getByText('Where the season finishes')).toBeInTheDocument()
})
