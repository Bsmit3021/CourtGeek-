import { fireEvent, render, screen } from '@testing-library/react'

import { IntentLink } from '@/components/shell/IntentLink'

const prefetch: unknown[] = []
jest.mock('next/link', () => ({
  __esModule: true,
  default: ({ prefetch: wanted, href, ...props }: { prefetch?: boolean | null; href: string }) => {
    prefetch.push(wanted)
    return <a href={href} {...props} />
  },
}))

beforeEach(() => { prefetch.length = 0 })

test.each([
  ['pointer', (el: Element) => fireEvent.mouseEnter(el)],
  ['keyboard focus', (el: Element) => fireEvent.focus(el)],
  ['touch', (el: Element) => fireEvent.touchStart(el)],
])('fetches its page only once reached by %s', (_how, reach) => {
  const mine = jest.fn()
  render(<IntentLink href="/games" onFocus={mine} onMouseEnter={mine} onTouchStart={mine}>Games</IntentLink>)
  expect(prefetch).toEqual([false])
  reach(screen.getByRole('link', { name: 'Games' }))
  expect(prefetch.at(-1)).toBeNull()
  expect(mine).toHaveBeenCalledTimes(1)
})
