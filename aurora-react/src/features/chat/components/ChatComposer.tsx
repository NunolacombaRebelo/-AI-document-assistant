import { useImperativeHandle, useRef, useState, type FormEvent } from 'react'
import { ArrowUp, FileText, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { OrbState } from '@/components/aurora/orb-states'
import { useTextareaHeight } from '@/components/aurora/useTextareaHeight'

export type ComposerControls = { insert: (value: string) => void }

export function ChatComposer({ initialDraft, saveDraft, submit, phase, onFocusChange, inputRef, controlsRef, onStop }: {
  initialDraft: string
  saveDraft: (value: string) => void
  submit: (value: string) => boolean
  phase: OrbState
  onFocusChange: (focused: boolean) => void
  onStop?: () => void
  inputRef: React.RefObject<HTMLTextAreaElement | null>
  controlsRef: React.RefObject<ComposerControls | null>
}) {
  const [draft, setDraft] = useState(initialDraft)
  const composing = useRef(false)
  const [composingText, setComposingText] = useState(false)
  const busy = phase === 'processing'

  useImperativeHandle(controlsRef, () => ({
    insert(value) {
      setDraft(value)
      saveDraft(value)
      inputRef.current?.focus()
    },
  }), [inputRef, saveDraft])

  useTextareaHeight(inputRef, draft)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!busy && !composing.current && draft.trim() && submit(draft)) {
      setDraft('')
      inputRef.current?.focus({ preventScroll: true })
    }
  }

  return <form className="composer" data-state={phase} data-draft={Boolean(draft.trim())} data-composing={composingText} onSubmit={onSubmit} aria-label="Message composer">
    <label htmlFor="question" className="sr-only">Ask about your documents</label>
    <textarea
      id="question"
      ref={inputRef}
      rows={1}
      value={draft}
      placeholder="Ask anything about your documents…"
      aria-describedby="composer-hint"
      onChange={(event) => {
        setDraft(event.target.value)
        saveDraft(event.target.value)
        onFocusChange(true)
      }}
      onFocus={() => onFocusChange(true)}
      onBlur={() => onFocusChange(false)}
      onCompositionStart={() => { composing.current = true; setComposingText(true) }}
      onCompositionEnd={() => { composing.current = false; setComposingText(false) }}
      onKeyDown={(event) => {
        if (event.key !== 'Enter' || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey ||
            event.nativeEvent.isComposing || event.keyCode === 229 || composing.current || event.defaultPrevented) return
        event.preventDefault()
        if (!event.repeat) event.currentTarget.form?.requestSubmit()
      }}
    />
    <div className="composer-footer">
      <span className="composer-scope"><FileText size={14} /> Indexed documents</span>
      {busy && <span className="composer-busy">Aurora is responding</span>}
      <Button className="send-button" variant="primary" size="icon" type={busy ? 'button' : 'submit'}
        data-pending={busy} disabled={!busy && !draft.trim()} aria-label={busy ? 'Stop generating' : 'Send message'}
        onClick={busy ? (event) => {
          onStop?.()
          if (event.detail === 0) inputRef.current?.focus({ preventScroll: true })
        } : undefined}>
        <ArrowUp className="send-arrow" size={20} strokeWidth={2.3} aria-hidden="true" />
        <Square className="send-stop" size={13} fill="currentColor" aria-hidden="true" />
      </Button>
    </div>
    <span id="composer-hint" className="sr-only">Enter sends. Shift+Enter adds a new line.</span>
  </form>
}
