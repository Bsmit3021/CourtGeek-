import { act, render } from '@testing-library/react'

import { useVisibilityPolling } from '@/components/live/useVisibilityPolling'

function Poller({ tick }: { tick: () => Promise<number | null> }) {
  useVisibilityPolling(tick)
  return null
}

describe('useVisibilityPolling timer recovery', () => {
  beforeEach(() => jest.useFakeTimers())
  afterEach(() => jest.useRealTimers())

  it('runs an overdue tick on wake (focus) when the sleeping timer did not fire', async () => {
    const tick = jest.fn().mockResolvedValue(6 * 3_600_000)
    render(<Poller tick={tick} />)
    await act(async () => {})
    expect(tick).toHaveBeenCalledTimes(1)
    // Machine sleep: the wall clock jumps past the due time, the timer has not fired.
    jest.setSystemTime(Date.now() + 7 * 3_600_000)
    await act(async () => { window.dispatchEvent(new Event('focus')) })
    expect(tick).toHaveBeenCalledTimes(2)
  })

  it('does not refetch on focus before the timer is due', async () => {
    const tick = jest.fn().mockResolvedValue(6 * 3_600_000)
    render(<Poller tick={tick} />)
    await act(async () => {})
    await act(async () => { window.dispatchEvent(new Event('focus')); window.dispatchEvent(new Event('online')) })
    expect(tick).toHaveBeenCalledTimes(1)
  })
})

describe('useVisibilityPolling restart', () => {
  beforeEach(() => jest.useFakeTimers())
  afterEach(() => jest.useRealTimers())

  it('a stopped loop restarts when the polled slate changes (the 1:00 AM switch)', async () => {
    // Last night's games are all final: the tick stops the loop.
    const tick = jest.fn().mockResolvedValue(null)
    const view = render(<PollerKeyed tick={tick} k="wed-1,wed-2" />)
    await act(async () => {})
    expect(tick).toHaveBeenCalledTimes(1)
    await act(async () => { await jest.advanceTimersByTimeAsync(3_600_000) })
    expect(tick).toHaveBeenCalledTimes(1)
    view.rerender(<PollerKeyed tick={tick} k="thu-1" />)
    await act(async () => {})
    expect(tick).toHaveBeenCalledTimes(2)
    // Same games, new render: no restart.
    view.rerender(<PollerKeyed tick={tick} k="thu-1" />)
    await act(async () => {})
    expect(tick).toHaveBeenCalledTimes(2)
  })
})

function PollerKeyed({ tick, k }: { tick: () => Promise<number | null>; k: string }) {
  useVisibilityPolling(tick, k)
  return null
}
