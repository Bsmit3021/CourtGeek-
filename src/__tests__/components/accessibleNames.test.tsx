import { render, screen } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import RootNotFound from '@/app/not-found'
import { DateStrip } from '@/components/schedule/DateStrip'

jest.mock('next/navigation', () => ({ usePathname: () => '/nothing', useRouter: () => ({ push: jest.fn() }) }))

test('a date button is named by the words it shows, then the full date', () => {
  render(<DateStrip day="2026-11-10" today="2026-11-10" count={(d) => (d === '2026-11-10' ? 3 : 0)} onSelect={() => {}} />)
  expect(screen.getByRole('button', { name: 'Today 10, 3 gms: Tuesday, November 10, 3 published games' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByRole('button', { name: 'Wed 11, –: Wednesday, November 11, 0 published games' })).toBeInTheDocument()
})

test('an unmatched address keeps the shell, one main landmark and one page heading', () => {
  render(<RootNotFound />)
  expect(screen.getAllByRole('main')).toHaveLength(1)
  expect(screen.getByRole('heading', { level: 1, name: 'Page not found' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Schedule' })).toHaveAttribute('href', '/games')
})

// jsdom has no layout, so the stylesheet rules the browser audit relied on are pinned here.
test('fields keep a visible edge, and phones scroll focus clear of the fixed bars', () => {
  const css = readFileSync(join(process.cwd(), 'src/app/globals.css'), 'utf8')
  expect(css).toMatch(/--field-border: #747474;/)
  expect(css).toMatch(/border-color: var\(--field-border\)/)
  expect(css).toMatch(/scroll-padding-bottom: calc\(80px/)
  expect(css).toMatch(/scroll-padding-top: calc\(var\(--shell-topbar-h\)/)
})
