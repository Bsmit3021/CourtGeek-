import { fireEvent, render, screen } from '@testing-library/react'
import { sizedLogo, TeamLogo } from '@/components/primitives/TeamLogo'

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

const MARK = 'https://a.espncdn.com/i/teamlogos/nba/500/bos.png'

test('asks ESPN for the size drawn, then the published file, then shows the code', () => {
  const view = render(<TeamLogo logo={MARK} abbreviation="BOS" name="Boston Celtics" />)
  const image = () => view.container.querySelector('img')!
  expect(image()).toHaveAttribute('src', 'https://a.espncdn.com/combiner/i?img=/i/teamlogos/nba/500/bos.png&w=96&h=96')
  fireEvent.error(image())
  expect(image()).toHaveAttribute('src', MARK)
  fireEvent.error(image())
  expect(view.container.querySelector('img')).toBeNull()
  expect(screen.getByRole('img', { name: 'Boston Celtics' })).toHaveTextContent('BOS')
})

test.each([
  'https://example.invalid/i/teamlogos/nba/500/bos.png',
  'https://a.espncdn.com/i/teamlogos/nba/500/bos.png?x=1',
  'https://a.espncdn.com/i/headshots/nba/players/full/1.png',
  '/athletes/local.png',
])('leaves any other address alone (%s)', (src) => {
  expect(sizedLogo(src)).toBe(src)
})
