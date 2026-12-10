import { useState } from 'react'
import { Pause, Play, ArrowRight, ArrowUpRight, BookOpen, FileSearch, Files, ListChecks, ScanSearch } from 'lucide-react'
import { LazyMotion, domAnimation } from 'motion/react'
import * as m from 'motion/react-m'
import { Link } from 'react-router'
import { RibbonField } from '@/components/aurora/RibbonField'
import { motion } from '@/components/aurora/aurora-motion'
import type { OrbState } from '@/components/aurora/orb-states'
import { Button } from '@/components/ui/button'

const prompts = [
  { label: 'Summarize key points', detail: 'Get the key takeaways', text: 'Summarize the main points in my indexed documents.', Icon: ListChecks },
  { label: 'Find a detail', detail: 'Look up a term or topic', text: 'Find the details about a specific clause, date, or figure in my documents.', Icon: ScanSearch },
  { label: 'Compare documents', detail: 'See where sources differ', text: 'Compare the key differences across my indexed documents.', Icon: Files },
  { label: 'Find action items', detail: 'Identify next steps', text: 'What action items or next steps are mentioned in my documents?', Icon: BookOpen },
]

export function ChatWelcome({ count, phase, animate, onPrompt, children }: {
  count: number | undefined
  phase: OrbState
  animate: boolean
  onPrompt: (prompt: string) => void
  children: React.ReactNode
}) {
  const [paused, setPaused] = useState(false)
  const motionLabel = paused ? 'Resume ribbon animation' : 'Pause ribbon animation'
  return <LazyMotion features={domAnimation} strict><m.section
    className="welcome"
    aria-labelledby="welcome-title"
    initial={animate ? { y: 7 } : false}
    animate={{ y: 0 }}
    transition={{ duration: animate ? motion.scene : 0, ease: motion.ease }}
  >
    <div className="welcome-scene">
      <RibbonField phase={phase} animate={animate && !paused} />
      <div className="welcome-intro">
        <h1 id="welcome-title">What can we <span>find today?</span></h1>
        <p>{count === 0
          ? 'Upload and index a PDF to ask questions about its contents.'
          : 'Ask questions about your documents and trace answers back to the source.'}</p>
      </div>
      {animate && <Button type="button" variant="ghost" size="icon" className="ribbon-toggle"
        aria-label={motionLabel} title={motionLabel} onClick={() => setPaused(value => !value)}>
        {paused ? <Play size={15} aria-hidden="true" /> : <Pause size={15} aria-hidden="true" />}
      </Button>}
    </div>
    {children}
    {count === 0
      ? <div className="welcome-documents"><Button asChild><Link to="/documents"><FileSearch size={17} /> Go to Documents <ArrowRight size={15} /></Link></Button></div>
      : <div className="suggestions" aria-label="Suggested prompts">
        {prompts.map(({ label, detail, text, Icon }) => <button key={label} type="button" aria-label={label} onClick={() => onPrompt(text)}>
          <span className="suggestion-icon"><Icon size={17} /></span>
          <span className="suggestion-copy"><strong>{label}</strong><span>{detail}</span></span>
          <ArrowUpRight size={14} className="suggestion-arrow" />
        </button>)}
      </div>}
  </m.section></LazyMotion>
}
