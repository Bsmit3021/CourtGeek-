import { fireEvent, render, screen } from '@testing-library/react'
import { TeamLogo } from '@/components/primitives/TeamLogo'

test('shows a readable abbreviation while the official mark loads and after an error', () => {
  render(<TeamLogo logo="https://example.invalid/bos.png" abbreviation="BOS" name="Boston Celtics" />)
  expect(screen.getByText('BOS')).toBeInTheDocument()
  fireEvent.error(screen.getByRole('img', { name: 'Boston Celtics' }))
  expect(screen.getByRole('img', { name: 'Boston Celtics' })).toHaveTextContent('BOS')
  expect(document.querySelector('img')).toBeNull()
})

test.each([[null], ['https://example.invalid/bos.png']])('a mark beside a written name says nothing (logo %s)', (logo) => {
  const view = render(<><TeamLogo logo={logo} abbreviation="BOS" name="Boston Celtics" decorative /><span>Boston Celtics</span></>)
  expect(screen.queryByRole('img', { name: 'Boston Celtics' })).toBeNull()
  expect(view.container.firstElementChild).toHaveAttribute('aria-hidden', 'true')
  expect(view.container.querySelector('img:not([alt=""])')).toBeNull()
})
