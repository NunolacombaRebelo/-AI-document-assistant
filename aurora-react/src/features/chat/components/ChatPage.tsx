import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { AuroraOrb } from '@/components/aurora/AuroraOrb'
import { auroraMotionStyle, useAuroraMotion } from '@/components/aurora/aurora-motion'
import { phaseLabels, type OrbState } from '@/components/aurora/orb-states'
import type { AssistantMessage } from '../state/chat-store'
import { useChat } from '../state/use-chat'
import { ChatComposer, type ComposerControls } from './ChatComposer'
import { ChatWelcome } from './ChatWelcome'
import { MessageList } from './MessageList'
import { useIndexStatus } from '@/features/documents/queries'
import '@/styles/aurora-chat.css'

const replyPhases = {
  pending: 'processing',
  complete: 'completed',
  failed: 'error',
  stopped: 'stopped',
} satisfies Record<AssistantMessage['status'], OrbState>

export function ChatPage() {
  const { activeId, conversations, store } = useChat()
  const active = conversations.find((item) => item.id === activeId)
  const reply = active?.messages.find((item): item is AssistantMessage =>
    item.id === active.currentReplyId && item.role === 'assistant')
  const [focus, setFocus] = useState<{ id: string | null; reply: AssistantMessage | undefined } | null>(null)
  if (focus && focus.id !== activeId) setFocus(null)
  const pending = reply?.status === 'pending'
  // A new response takes precedence over focus that was already present during the request.
  const focused = focus?.id === activeId && focus.reply === reply
  const phase: OrbState = pending ? 'processing' : focused ? 'focused' : reply ? replyPhases[reply.status] : 'idle'
  const animate = useAuroraMotion()
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const composerRef = useRef<ComposerControls>(null)
  const focusAfterSubmit = useRef(false)
  const restoringFocus = useRef(false)
  const { data } = useIndexStatus()

  useLayoutEffect(() => {
    if (focusAfterSubmit.current) {
      restoringFocus.current = true
      inputRef.current?.focus({ preventScroll: true })
      restoringFocus.current = false
      focusAfterSubmit.current = false
    }
  }, [activeId])

  const retry = useCallback((messageId: string) => {
    if (activeId) store.retry(activeId, messageId)
  }, [activeId, store])

  const stop = useCallback(() => {
    if (activeId) store.abort(activeId)
  }, [activeId, store])

  const composer = <ChatComposer
    key={activeId ?? 'new'}
    inputRef={inputRef}
    controlsRef={composerRef}
    initialDraft={store.getDraft(activeId)}
    saveDraft={(value) => store.saveDraft(activeId, value)}
    submit={(value) => {
      const accepted = store.submit(activeId, value)
      if (accepted && !activeId) focusAfterSubmit.current = true
      return accepted
    }}
    phase={phase}
    onFocusChange={(hasFocus) => {
      if (restoringFocus.current) return
      setFocus((current) => hasFocus ? (focused ? current : { id: activeId, reply }) : (current?.id === activeId ? null : current))
    }}
    onStop={stop}
  />

  return <div
    className={`chat-page aurora-chat${active ? '' : ' chat-empty'}`}
    data-orb-phase={phase} data-aurora-motion={animate} style={auroraMotionStyle}
  >
    {active ? <>
      <div className="chat-presence">
        <div className="chat-width chat-presence-inner">
          <AuroraOrb state={phase} animated={animate && !pending} miniature />
          <strong>Aurora</strong><span>{phase === 'processing' ? 'Responding' : phase === 'error' ? 'Response failed' : phaseLabels[phase]}</span>
        </div>
      </div>
      <MessageList key={active.id} conversation={active} loading={pending} animate={animate}
        retry={retry} loadScroll={store.getScroll} saveScroll={store.saveScroll} />
      <div className="composer-dock">
        <div className="chat-width">{composer}<p className="composer-note">Each question is answered independently from your indexed documents.</p></div>
      </div>
    </> : <ChatWelcome count={data?.documents_indexed} phase={phase} animate={animate}
      onPrompt={(prompt) => composerRef.current?.insert(prompt)}>{composer}</ChatWelcome>}
  </div>
}
