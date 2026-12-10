import { useSyncExternalStore, type CSSProperties } from 'react'
import type { OrbState } from './orb-states'

export const motion = {
  fast: 0.16,
  standard: 0.24,
  scene: 0.42,
  ease: [0.2, 0.72, 0.28, 1] as const,
}

export const orbitalRate: Record<OrbState, number> = {
  idle: 0.78,
  focused: 1,
  processing: 1.85,
  completed: 0.78,
  error: 0.57,
  stopped: 0,
}

export const auroraMotionStyle = {
  '--lab-fast': `${motion.fast}s`,
  '--lab-standard': `${motion.standard}s`,
  '--lab-scene': `${motion.scene}s`,
  '--lab-ease': `cubic-bezier(${motion.ease.join(',')})`,
} as CSSProperties

const reducedMotionQuery = '(prefers-reduced-motion: reduce)'

function subscribeReducedMotion(notify: () => void) {
  const preference = window.matchMedia(reducedMotionQuery)
  preference.addEventListener('change', notify)
  return () => preference.removeEventListener('change', notify)
}

function subscribeVisibility(notify: () => void) {
  document.addEventListener('visibilitychange', notify)
  return () => document.removeEventListener('visibilitychange', notify)
}

export function useAuroraMotion() {
  const reduced = useSyncExternalStore(
    subscribeReducedMotion,
    () => window.matchMedia(reducedMotionQuery).matches,
    () => true,
  )
  const visible = useSyncExternalStore(
    subscribeVisibility,
    () => document.visibilityState !== 'hidden',
    () => false,
  )
  return !reduced && visible
}
