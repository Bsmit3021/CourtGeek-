import { render, screen } from '@testing-library/react'

import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'

const widths = (scroll: number, client: number) => {
  jest.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(scroll)
  jest.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(client)
}
const table = <SidewaysScroll label="Standings table"><table><tbody><tr><td>1</td></tr></tbody></table></SidewaysScroll>

afterEach(() => jest.restoreAllMocks())

test('adds no tab stop while the table fits', () => {
  widths(300, 300)
  const view = render(table)
  expect(screen.queryByRole('region')).toBeNull()
  expect(view.container.firstElementChild).not.toHaveAttribute('tabindex')
})

test('is a named, focusable region once columns are out of view', () => {
  widths(600, 300)
  render(table)
  expect(screen.getByRole('region', { name: 'Standings table, scrolls sideways' })).toHaveAttribute('tabindex', '0')
})
