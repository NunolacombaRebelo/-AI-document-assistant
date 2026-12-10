import { lazy, memo, Suspense, useCallback, useMemo, useRef, type ComponentProps, type ComponentType } from 'react'
import { CircleAlert, RotateCcw, Square } from 'lucide-react'
import { Link } from 'react-router'
import { AuroraOrb } from '@/components/aurora/AuroraOrb'
import { CopyButton } from '@/components/shared/CopyButton'
import { Button } from '@/components/ui/button'
import type { AskResponse } from '@/lib/api'
import type { Message } from '../state/chat-store'
import { CitationList } from './CitationList'
import { uniqueSources } from './citations'
type MarkdownProps = ComponentProps<typeof import('./MarkdownRenderer').MarkdownRenderer>

const MarkdownRenderer = lazy<ComponentType<MarkdownProps>>(() => import('./MarkdownRenderer').then(
  (module) => ({ default: module.MarkdownRenderer }),
  () => ({ default: ({ content }: { content: string }) => <p className="whitespace-pre-wrap">{content}</p> }),
))

const abstentionMessages: Record<string, string> = {
  no_relevant_context: 'I couldn’t find enough relevant information in the indexed documents to answer that question.',
  llm_not_configured: 'The AI model is currently unconfigured. You can still try document search.',
  empty_model_response: 'The AI service returned an empty response. Please try again.',
  model_abstained: 'I couldn’t provide a sufficiently supported answer from the available documents.',
  missing_valid_citations: 'I couldn’t verify the generated response against the retrieved sources.',
}

function Answer({ response }: { response: AskResponse }) {
  const detailsRef = useRef<HTMLDetailsElement>(null)
  const sources = useMemo(() => uniqueSources(response.citations), [response.citations])
  const showSource = useCallback((index: number) => {
    const details = detailsRef.current
    if (!details) return
    details.open = true
    const target = details.querySelector<HTMLElement>(`[data-source-index="${index}"]`)
    target?.focus({ preventScroll: true })
    target?.scrollIntoView?.({ block: 'nearest' })
  }, [])
  const reason = response.reason ?? ''
  if (!response.answer) return <div className="abstention">
    <p>{Object.hasOwn(abstentionMessages, reason) ? abstentionMessages[reason] : 'I couldn’t provide a grounded answer from the available documents.'}</p>
    {['no_relevant_context', 'llm_not_configured'].includes(reason) &&
      <Link to="/documents">{response.reason === 'no_relevant_context' ? 'Upload or index documents' : 'Search documents'}</Link>}
  </div>

  return <>
    <Suspense fallback={<p className="muted" role="status">Formatting answer…</p>}>
      <MarkdownRenderer content={response.answer} sources={sources} onSource={showSource} />
    </Suspense>
    <CitationList sources={sources} detailsRef={detailsRef} />
    <div className="message-actions"><CopyButton text={response.answer} label="Copy answer" /></div>
  </>
}

export const ChatMessage = memo(function ChatMessage({ message, busy, animate, retry }: {
  message: Message
  busy: boolean
  animate: boolean
  retry: (id: string) => void
}) {
  if (message.role === 'user') return <article className="user-message" aria-label="Your message">
    <div className="user-bubble">{message.content}</div>
    <div className="message-actions"><CopyButton text={message.content} label="Copy message" /></div>
  </article>

  return <article className="assistant-message" aria-label="Aurora response">
    <AuroraOrb state={message.status === 'pending' ? 'processing' : message.status === 'failed' ? 'error' : message.status === 'stopped' ? 'stopped' : 'idle'} animated={animate && message.status === 'pending'} miniature />
    <div className="assistant-body">
      <div className="assistant-name">Aurora</div>
      {message.status === 'pending' && <div className="thinking" role="status">Aurora is thinking…</div>}
      {message.status === 'failed' && <div className="chat-error">
        <p role="alert"><CircleAlert size={17} /> {message.error}</p>
        <Button variant="secondary" size="compact" disabled={busy} onClick={() => retry(message.id)}><RotateCcw size={14} /> Retry</Button>
      </div>}
      {message.status === 'stopped' && <div className="stopped">
        <Square size={15} />
        <span>Generation stopped.</span>
        <Button variant="secondary" size="compact" disabled={busy} onClick={() => retry(message.id)}><RotateCcw size={14} /> Retry</Button>
      </div>}
      {message.status === 'complete' && <Answer response={message.response} />}
    </div>
  </article>
})
