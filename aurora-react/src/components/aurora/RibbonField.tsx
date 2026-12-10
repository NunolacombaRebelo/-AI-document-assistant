import { AuroraOrb } from './AuroraOrb'
import type { OrbState } from './orb-states'

/** Static contour lines give the moving ribbon a fixed spatial reference. */
export function RibbonField({ phase, animate }: { phase: OrbState; animate: boolean }) {
  return <div className="ribbon-field chat-orb-stage" aria-hidden="true">
    <div className="chat-atmosphere" />
    <svg className="field-contours" viewBox="0 0 560 380" fill="none" preserveAspectRatio="xMidYMid slice">
      <g transform="rotate(-19 280 190)" stroke="currentColor">
        {Array.from({ length: 27 }, (_, i) => <ellipse key={i}
          cx={300 + i * 1.8} cy={192 - i * 1.1} rx={95 + i * 8} ry={49 + i * 5}
          strokeWidth={i % 6 === 0 ? 1.1 : .55} />)}
      </g>
    </svg>
    <AuroraOrb state={phase} animated={animate} />
  </div>
}
