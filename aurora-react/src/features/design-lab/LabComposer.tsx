import { useImperativeHandle, useRef, useState, type FormEvent, type Ref } from 'react'
import { ArrowUp, CornerDownLeft, FileText, Square } from 'lucide-react'
import { useTextareaHeight } from '@/components/aurora/useTextareaHeight'
import type { OrbState } from '@/components/aurora/orb-states'

export type LabComposerHandle = { focus: () => void }

export function LabComposer({ draft, setDraft, state, input, onFocus, onBlur, submit, stop }: {
  draft: string
  setDraft: (text: string) => void
  state: OrbState
  input: Ref<LabComposerHandle>
  onFocus: () => void
  onBlur: () => void
  submit: () => void
  stop: () => void
}) {
  const fieldRef = useRef<HTMLTextAreaElement>(null)
  const composing = useRef(false)
  const [composingText, setComposingText] = useState(false)
  const pending = state === 'processing'

  useImperativeHandle(input, () => ({
    focus: () => fieldRef.current?.focus({ preventScroll: true }),
  }), [])

  useTextareaHeight(fieldRef, draft)

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!composing.current && !pending && draft.trim()) submit()
  }

  return <form className="lab-composer" data-state={state} data-has-draft={Boolean(draft.trim())} data-composing={composingText} aria-label="Preview composer" onSubmit={handleSubmit}>
    <label className="sr-only" htmlFor="lab-prompt">Ask about your documents</label>
    <textarea id="lab-prompt" rows={1} ref={fieldRef} value={draft} onChange={(event) => setDraft(event.target.value)}
      placeholder="Ask about your documents…" aria-describedby="lab-composer-hint"
      onFocus={onFocus} onBlur={onBlur}
      onCompositionStart={() => { composing.current = true; setComposingText(true) }}
      onCompositionEnd={() => { composing.current = false; setComposingText(false) }}
      onKeyDown={(event) => {
        if (event.key !== 'Enter' || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey ||
          event.nativeEvent.isComposing || event.keyCode === 229 || composing.current || event.defaultPrevented) return
        event.preventDefault()
        if (!event.repeat) event.currentTarget.form?.requestSubmit()
      }} />
    <div className="lab-composer-footer">
      <span className="lab-composer-scope"><FileText size={14} /> Document chat preview</span>
      <span className="lab-key-hint" aria-hidden="true" data-pending={pending}><CornerDownLeft size={13} /> Enter to send</span>
      <button className="lab-send" type={pending ? 'button' : 'submit'} data-pending={pending}
        aria-label={pending ? 'Stop generating' : 'Send preview prompt'}
        title={pending ? 'Stop generating' : 'Send preview prompt'}
        onClick={pending ? stop : undefined} disabled={!pending && !draft.trim()}>
        <ArrowUp className="lab-send-arrow" size={20} strokeWidth={2} aria-hidden="true" />
        <Square className="lab-send-stop" size={13} fill="currentColor" aria-hidden="true" />
      </button>
    </div>
    <span id="lab-composer-hint" className="sr-only">Enter sends a simulated prompt. Shift+Enter adds a new line.</span>
  </form>
}
