export const orbStates = ['idle', 'focused', 'processing', 'completed', 'error', 'stopped'] as const

export type OrbState = (typeof orbStates)[number]

export const phaseLabels: Record<OrbState, string> = {
  idle: 'Ready',
  focused: 'Composer focused',
  processing: 'Aurora is thinking',
  completed: 'Response ready',
  error: 'Preview failed',
  stopped: 'Generation stopped',
}
