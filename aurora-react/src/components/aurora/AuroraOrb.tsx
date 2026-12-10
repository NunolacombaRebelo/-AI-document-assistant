import { memo, useEffect, useId, useRef } from 'react'
import { orbitalRate } from './aurora-motion'
import type { OrbState } from './orb-states'
import './orb.css'

type Curve = readonly number[]

function draw(points: Curve) {
  return `M ${points.slice(0, 2).join(' ')} C ${points.slice(2, 8).join(' ')} C ${points.slice(8).join(' ')}`
}

function reverse(points: Curve) {
  const pairs = []
  for (let index = points.length - 2; index >= 0; index -= 2) {
    pairs.push(points[index], points[index + 1])
  }
  return pairs
}

function ribbon(upper: Curve, lower: Curve, lines: number) {
  const contours = Array.from({ length: lines }, (_, index) => {
    const t = ((index + 1) / (lines + 1)) ** 1.35
    return draw(upper.map((point, i) => Math.round((point + (lower[i] - point) * t) * 10) / 10))
  })
  return {
    surface: `${draw(upper)} ${draw(reverse(lower)).replace(/^M/, 'L')} Z`,
    edge: draw(upper),
    contours,
  }
}

const back = ribbon(
  [69, 200, 128, 187, 115, 62, 215, 52, 302, 43, 356, 108, 452, 43],
  [69, 200, 153, 230, 161, 141, 249, 104, 329, 76, 372, 161, 452, 43],
  19,
)
const front = ribbon(
  [70, 122, 141, 57, 189, 134, 252, 158, 325, 188, 379, 133, 455, 100],
  [70, 122, 153, 106, 168, 244, 273, 241, 352, 238, 386, 154, 455, 100],
  25,
)
const fold = ribbon(
  [160, 99, 188, 112, 226, 147, 252, 158, 324, 188, 371, 140, 426, 116],
  [160, 99, 187, 129, 215, 160, 254, 178, 317, 202, 365, 147, 426, 116],
  7,
)

export function AuroraGlyph({ size = 24 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
    <path d="M2.8 14.4c3.4.8 3.9-6.8 8.4-7.3 3.7-.5 5.6 3.7 10 1.1M3.2 11.1c4.3-1.7 5.4 6.4 10 6.2 3.8-.2 5.5-5.4 8-5.9"
      stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    <path d="M7.2 11.6c2-2.7 3.5-3.3 6.3-1.8 2.2 1.1 3.9 2.6 6.8.8"
      stroke="currentColor" strokeOpacity=".45" strokeWidth="1.1" strokeLinecap="round" />
  </svg>
}

export const AuroraOrb = memo(function AuroraOrb({ state, animated, miniature = false }: {
  state: OrbState
  animated: boolean
  miniature?: boolean
}) {
  const id = useId()
  const svg = useRef<SVGSVGElement>(null)
  const currentRate = useRef(orbitalRate.idle)
  const paint = (name: string) => `url(#${id}-${name})`

  useEffect(() => {
    if (!animated || miniature || !svg.current?.getAnimations) return
    const animations = svg.current.getAnimations({ subtree: true }).filter((animation) =>
      'animationName' in animation && typeof animation.animationName === 'string' &&
      animation.animationName.startsWith('lab-ribbon-'),
    )
    if (!animations.length) return

    const from = currentRate.current
    const to = orbitalRate[state]
    let start: number | undefined
    let frame: number
    function easeRate(now: number) {
      start ??= now
      const t = Math.min((now - start) / 620, 1)
      currentRate.current = from + (to - from) * (1 - (1 - t) ** 3)
      for (const animation of animations) animation.updatePlaybackRate(currentRate.current)
      if (t < 1) frame = requestAnimationFrame(easeRate)
    }

    if (from === to) {
      for (const animation of animations) animation.updatePlaybackRate(to)
      return
    }
    frame = requestAnimationFrame(easeRate)
    return () => cancelAnimationFrame(frame)
  }, [animated, miniature, state])

  if (miniature) return <span className="lab-orb-mini" data-orb-state={state} data-animated={animated} aria-hidden="true"><AuroraGlyph size={23} /></span>

  return <svg ref={svg} className="lab-orb" data-orb-state={state} data-animated={animated}
    viewBox="0 0 520 286" fill="none" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id={`${id}-back`} x1="74" y1="183" x2="348" y2="36" gradientUnits="userSpaceOnUse">
        <stop stopColor="var(--orb-depth)" stopOpacity=".18" />
        <stop offset=".3" stopColor="var(--orb-violet)" stopOpacity=".72" />
        <stop offset=".56" stopColor="var(--orb-silk)" stopOpacity=".85" />
        <stop offset=".82" stopColor="var(--orb-depth)" />
        <stop offset="1" stopColor="var(--orb-blue)" stopOpacity=".45" />
      </linearGradient>
      <linearGradient id={`${id}-front`} x1="198" y1="243" x2="337" y2="75" gradientUnits="userSpaceOnUse">
        <stop stopColor="var(--orb-depth)" />
        <stop offset=".23" stopColor="var(--orb-violet)" stopOpacity=".72" />
        <stop offset=".44" stopColor="var(--orb-silk)" stopOpacity=".98" />
        <stop offset=".62" stopColor="var(--orb-state-light)" stopOpacity=".82" />
        <stop offset="1" stopColor="var(--orb-depth)" stopOpacity=".15" />
      </linearGradient>
      <linearGradient id={`${id}-fold`} x1="146" y1="107" x2="396" y2="137" gradientUnits="userSpaceOnUse">
        <stop stopColor="var(--orb-depth)" stopOpacity="0" />
        <stop offset=".28" stopColor="var(--orb-violet)" stopOpacity=".28" />
        <stop offset=".59" stopColor="var(--orb-rim)" stopOpacity=".92" />
        <stop offset=".76" stopColor="var(--orb-blue)" stopOpacity=".76" />
        <stop offset="1" stopColor="var(--orb-state-light)" stopOpacity="0" />
      </linearGradient>
      <linearGradient id={`${id}-thread`} x1="73" y1="145" x2="437" y2="95" gradientUnits="userSpaceOnUse">
        <stop stopColor="var(--orb-violet)" stopOpacity="0" />
        <stop offset=".24" stopColor="var(--orb-silk)" stopOpacity=".88" />
        <stop offset=".49" stopColor="var(--orb-rim)" />
        <stop offset=".74" stopColor="var(--orb-blue)" />
        <stop offset="1" stopColor="var(--orb-state-light)" stopOpacity=".08" />
      </linearGradient>
      <radialGradient id={`${id}-wash`}>
        <stop stopColor="var(--orb-state-light)" stopOpacity=".44" />
        <stop offset=".56" stopColor="var(--orb-state-light)" stopOpacity=".14" />
        <stop offset="1" stopColor="var(--orb-state-light)" stopOpacity="0" />
      </radialGradient>
    </defs>
    <ellipse className="lab-orb-wash" cx="268" cy="160" rx="236" ry="118" fill={paint('wash')} />
    <path className="lab-orb-trace" d="M48 207C154 236 143 93 246 68C334 47 387 103 471 48"
      stroke={paint('thread')} strokeWidth=".72" />
    <path className="lab-orb-trace" d="M57 115C149 69 190 214 278 215C370 216 403 137 475 104"
      stroke={paint('thread')} strokeWidth=".56" />
    <g className="lab-orb-back">
      <path d={back.surface} fill={paint('back')} />
      <path d={back.edge} stroke={paint('thread')} strokeWidth="1.25" opacity=".74" />
      {back.contours.map((path, i) => <path key={path} d={path} stroke={paint('thread')}
        strokeWidth={i % 6 === 0 ? .82 : .45} opacity={i % 4 === 0 ? .51 : .29} />)}
    </g>
    <g className="lab-orb-front">
      <path d={front.surface} fill={paint('front')} />
      {front.contours.map((path, i) => <path key={path} d={path} stroke={paint('thread')}
        strokeWidth={i % 7 === 0 ? .85 : .5} opacity={i % 3 === 0 ? .63 : .32} />)}
      <path d={fold.surface} fill={paint('fold')} />
      <path d={front.edge} stroke={paint('thread')} strokeWidth="1.9" opacity=".86" />
      <g className="lab-orb-sheen">
        <path d={fold.edge} stroke={paint('thread')} strokeWidth="2.6" opacity=".77" />
        {fold.contours.map((path) => <path key={path} d={path} stroke={paint('thread')} strokeWidth=".5" opacity=".5" />)}
      </g>
      <path className="lab-orb-confirmation" d={front.edge} stroke={paint('thread')} strokeWidth="2.7" />
    </g>
  </svg>
})
