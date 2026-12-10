import { useEffect, useRef, useState } from 'react'
import {
  Activity, ArrowUpRight, BookOpen, Check, Circle, CircleAlert, Columns2, Focus,
  ListChecks, RotateCcw, Search, Square,
} from 'lucide-react'
import { domAnimation, LazyMotion } from 'motion/react'
import { div as MotionDiv, section as MotionSection } from 'motion/react-m'
import { AuroraOrb } from '@/components/aurora/AuroraOrb'
import { LabChrome, type LabTheme } from './LabChrome'
import { LabComposer, type LabComposerHandle } from './LabComposer'
import { auroraMotionStyle, motion, useAuroraMotion } from '@/components/aurora/aurora-motion'
import { orbStates, phaseLabels, type OrbState } from '@/components/aurora/orb-states'
import './design-lab.css'

const prompts = [
  { title: 'Summarize a document', note: 'Get the key takeaways', prompt: 'Summarize the main points of my documents.', Icon: BookOpen },
  { title: 'Find a specific detail', note: 'Look up a term or topic', prompt: 'Find information in my documents about ', Icon: Search },
  { title: 'Compare sources', note: 'See where documents differ', prompt: 'Compare what my documents say about ', Icon: Columns2 },
  { title: 'Extract action items', note: 'Identify next steps', prompt: 'What actions and next steps are mentioned in my documents?', Icon: ListChecks },
]

const stateIcons = { idle: Circle, focused: Focus, processing: Activity, completed: Check, error: CircleAlert, stopped: Square }
const feedback = {
  processing: 'Waiting for the preview response.',
  completed: 'This sample shows where Aurora will display your grounded answer and its sources.',
  error: 'This simulates a failed response. Retry the prompt or choose another state.',
  stopped: 'The simulated response was stopped. Your prompt is ready to retry.',
}

export function DesignLab() {
  const [theme, setTheme] = useState<LabTheme>('dark')
  const [state, setState] = useState<OrbState>('idle')
  const [draft, setDraft] = useState('')
  const [lastPrompt, setLastPrompt] = useState('')
  const input = useRef<LabComposerHandle>(null)
  const timer = useRef<number | undefined>(undefined)
  const animate = useAuroraMotion()

  useEffect(() => () => window.clearTimeout(timer.current), [])

  function setScene(next: OrbState) {
    window.clearTimeout(timer.current)
    timer.current = undefined
    if (next === 'focused') input.current?.focus()
    setState(next)
  }

  function runPreview(question: string) {
    if (timer.current !== undefined || !question.trim()) return
    setLastPrompt(question)
    setState('processing')
    timer.current = window.setTimeout(() => {
      timer.current = undefined
      setState('completed')
    }, 2200)
  }

  function reset() {
    setScene('idle')
    setDraft('')
    setLastPrompt('')
  }

  return <LazyMotion features={domAnimation} strict>
    <div className="lab-motion-scope" style={auroraMotionStyle}>
      <LabChrome theme={theme} onTheme={setTheme} onReset={reset} animate={animate}>
        <div className="lab-body" data-orb-phase={state}>
          <div className="lab-chat">
            <MotionDiv className="lab-intro"
              initial={animate ? { opacity: 0, y: 9 } : false}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: animate ? motion.scene : 0, ease: motion.ease }}>
              <div className="lab-orb-stage">
                <div className="lab-atmosphere" aria-hidden="true" />
                <AuroraOrb state={state} animated={animate} />
              </div>
              <div className="lab-headline">
                <h1>Ask your <span>documents.</span></h1>
                <p>Find answers in your knowledge library and follow them back to the source.</p>
              </div>
            </MotionDiv>

            <div className="lab-conversation">
              <LabComposer draft={draft} setDraft={setDraft} state={state} input={input}
                onFocus={() => setState((current) => current === 'idle' ? 'focused' : current)}
                onBlur={() => setState((current) => current === 'focused' ? 'idle' : current)}
                submit={() => {
                  runPreview(draft)
                  setDraft('')
                }}
                stop={() => setScene('stopped')} />
              <div role="status" aria-live="polite" aria-atomic="true" className="lab-feedback-region">
                {state in feedback && <MotionSection className="lab-feedback" data-state={state}
                  initial={animate ? { opacity: 0, y: 5 } : false}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: animate ? motion.standard : 0, ease: motion.ease }}
                  aria-label={phaseLabels[state]}>
                  <AuroraOrb state={state} animated={animate} miniature />
                  <div className="lab-feedback-copy">
                    <strong>{phaseLabels[state]}</strong>
                    <p>{feedback[state as keyof typeof feedback]}</p>
                    {lastPrompt && <p className="lab-feedback-prompt">{lastPrompt}</p>}
                  </div>
                  {(state === 'error' || state === 'stopped') && lastPrompt &&
                    <button type="button" className="lab-retry" onClick={() => runPreview(lastPrompt)}><RotateCcw size={15} /> Retry</button>}
                </MotionSection>}
              </div>

              <section className="lab-suggestions" aria-labelledby="lab-suggestion-label">
                <h2 id="lab-suggestion-label">Suggested prompts</h2>
                <div className="lab-suggestion-grid">
                  {prompts.map(({ title, note, prompt, Icon }) => <button type="button" className="lab-suggestion"
                    key={title} onClick={() => {
                      setDraft(prompt)
                      input.current?.focus()
                    }}>
                    <span className="lab-suggestion-icon"><Icon size={17} strokeWidth={1.7} /></span>
                    <span className="lab-suggestion-copy"><strong>{title}</strong><span>{note}</span></span>
                    <ArrowUpRight className="lab-suggestion-arrow" size={15} aria-hidden="true" />
                  </button>)}
                </div>
              </section>
            </div>
          </div>

          <aside className="lab-controls" id="lab-controls" aria-labelledby="lab-controls-title">
            <div className="lab-controls-heading">
              <h2 id="lab-controls-title">Orb states</h2><Activity size={16} aria-hidden="true" />
            </div>
            <p>Preview how Aurora responds.</p>
            <div className="lab-states" role="group" aria-label="Orb states">
              {orbStates.map((item) => {
                const Icon = stateIcons[item]
                return <button type="button" key={item} aria-pressed={state === item} onClick={() => setScene(item)}>
                  <Icon size={15} aria-hidden="true" /><span>{item}</span>
                  <span className="lab-state-dot" aria-hidden="true" />
                </button>
              })}
            </div>
            <div className="lab-controls-note"><span aria-hidden="true" /> Local preview session</div>
          </aside>
        </div>
      </LabChrome>
    </div>
  </LazyMotion>
}
