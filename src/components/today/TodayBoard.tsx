'use client'

import type { ComponentProps } from 'react'

import { DailySlate } from '@/components/schedule/DailySlate'
import { ProjectionPreview } from '@/components/today/ProjectionPreview'

/** Today's slate with the projection preview for whichever date is selected. */
export function TodayBoard({ preview, ...slate }: Omit<ComponentProps<typeof DailySlate>, 'below'> & {
  preview: Omit<ComponentProps<typeof ProjectionPreview>, 'day'>
}) {
  return <DailySlate {...slate} below={(day) => <ProjectionPreview {...preview} day={day} />} />
}
