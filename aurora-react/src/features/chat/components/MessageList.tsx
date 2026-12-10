import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ChatMessage } from './ChatMessage'
import type { Conversation, ScrollPosition } from '../state/chat-store'

const nearBottomDistance = 84

export function MessageList({ conversation, loading, animate, retry, loadScroll, saveScroll }: {
  conversation: Conversation
  loading: boolean
  animate: boolean
  retry: (id: string) => void
  loadScroll: (id: string) => ScrollPosition | undefined
  saveScroll: (id: string, top: ScrollPosition) => void
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const [showJump, setShowJump] = useState(false)

  useLayoutEffect(() => {
    const element = viewport.current
    const messageColumn = content.current
    if (!element || !messageColumn) return
    const saved = loadScroll(conversation.id)
    element.scrollTop = typeof saved === 'number' ? saved : element.scrollHeight
    pinned.current = element.scrollHeight - element.clientHeight - element.scrollTop < nearBottomDistance
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
      if (pinned.current) element.scrollTop = element.scrollHeight
    })
    observer?.observe(element)
    observer?.observe(messageColumn)
    return () => observer?.disconnect()
  }, [conversation.id, loadScroll])

  useLayoutEffect(() => {
    const element = viewport.current
    if (element && pinned.current) element.scrollTop = element.scrollHeight
  }, [conversation.messages])

  function jump() {
    const element = viewport.current
    if (!element) return
    pinned.current = true
    element.scrollTop = element.scrollHeight
    saveScroll(conversation.id, 'latest')
    element.focus({ preventScroll: true })
    setShowJump(false)
  }

  return <div className="message-region">
    <div
      ref={viewport}
      className="message-viewport"
      role="log"
      aria-label="Conversation messages"
      aria-relevant="additions text"
      tabIndex={0}
      onScroll={(event) => {
        const element = event.currentTarget
        pinned.current = element.scrollHeight - element.clientHeight - element.scrollTop < nearBottomDistance
        saveScroll(conversation.id, pinned.current ? 'latest' : element.scrollTop)
        setShowJump(!pinned.current)
      }}
    >
      <div className="chat-width conversation" ref={content}>
        {conversation.messages.map((message) => <ChatMessage key={message.id} message={message} busy={loading} animate={animate} retry={retry} />)}
      </div>
    </div>
    {showJump && <Button className="jump-button" size="compact" onClick={jump}><ArrowDown size={15} /> Jump to latest</Button>}
  </div>
}
