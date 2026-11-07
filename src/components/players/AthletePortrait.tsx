'use client'

import type { AthleteIdentity, AthleteImageAsset } from '@/lib/athleteIdentity'
import { PlayerHeadshot } from './PlayerHeadshot'

/** The profile-sized PlayerHeadshot; kept so existing imports keep working. */
export function AthletePortrait({ identity, name, jersey, asset = null }: {
  identity: AthleteIdentity
  name: string | null
  jersey: string | null
  asset?: AthleteImageAsset | null
}) {
  return <PlayerHeadshot identity={identity} name={name} jersey={jersey} asset={asset} context="player-profile" size="lg" />
}
