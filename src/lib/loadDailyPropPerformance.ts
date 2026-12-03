import fs from 'node:fs'
import path from 'node:path'
import { getPlayerHistoryArtifact } from './courtgeekPlayerHistory'
import { readSnapshots, SNAPSHOT_DIR } from './savedForecast'
import { previousEasternDay, scorePropPerformance, type PropArchive } from './dailyPropPerformance'

/** Build-time join of saved pregame lines, sealed forecasts and final observations. */
export function loadDailyPropPerformance(now = Date.now()) {
  const day = previousEasternDay(now)
  let archive: PropArchive | null = null
  try {
    archive = JSON.parse(fs.readFileSync(path.join(process.cwd(), 'backend/data/courtgeek/prop_line_archive', day + '.json'), 'utf8')) as PropArchive
  } catch { /* No archived lines for the day. */ }
  const history = archive ? getPlayerHistoryArtifact() : null
  return scorePropPerformance(day, archive, history ? readSnapshots(path.join(process.cwd(), SNAPSHOT_DIR)) : new Map(), history?.players ?? {})
}
