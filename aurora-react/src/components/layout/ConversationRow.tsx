import { useId, useRef, useState } from 'react'
import { Ellipsis, MessageSquare, Pencil, Trash2 } from 'lucide-react'
import { DropdownMenu } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { Confirm, Modal } from '@/components/ui/dialog'
import type { Conversation } from '@/features/chat/state/chat-store'

export function ConversationRow({ conversation, active, onSelect, onRename, onDelete, onRestoreFocus }: {
  conversation: Conversation
  active: boolean
  onSelect: () => void
  onRename: (title: string) => void
  onDelete: () => void
  onRestoreFocus: () => void
}) {
  const [action, setAction] = useState<'rename' | 'delete' | null>(null)
  const [title, setTitle] = useState(conversation.title)
  const titleId = useId()
  const titleInput = useRef<HTMLInputElement>(null)
  const actionPending = useRef(false)
  const triggerRef = useRef<HTMLButtonElement>(null)

  function restoreFocus() {
    if (triggerRef.current?.isConnected) triggerRef.current.focus()
    else onRestoreFocus()
  }

  return <li className={active ? 'history-row history-active' : 'history-row'}>
    <button type="button" className="history-select" aria-current={active ? 'true' : undefined} title={conversation.title} onClick={onSelect}>
      <MessageSquare size={15} /><span>{conversation.title}</span>
    </button>
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button ref={triggerRef} variant="ghost" size="icon" className="history-menu" aria-label={`Options for ${conversation.title}`}><Ellipsis size={17} /></Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="dropdown" align="end" sideOffset={5}
          onCloseAutoFocus={(event) => {
            if (actionPending.current) {
              event.preventDefault()
              actionPending.current = false
            }
          }}>
          <DropdownMenu.Item onSelect={() => {
            actionPending.current = true
            setTitle(conversation.title)
            setAction('rename')
          }}><Pencil size={15} /> Rename</DropdownMenu.Item>
          <DropdownMenu.Item className="danger-text" onSelect={() => {
            actionPending.current = true
            setAction('delete')
          }}><Trash2 size={15} /> Delete</DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
    <Modal title="Rename conversation" description="Choose a title for this conversation." open={action === 'rename'}
      onOpenChange={(open) => { if (!open) setAction(null) }} restoreFocus={restoreFocus} initialFocus={titleInput}>
      <form className="dialog-form" onSubmit={(event) => {
        event.preventDefault()
        if (!title.trim()) return
        onRename(title)
        setAction(null)
      }}>
        <label htmlFor={titleId}>Conversation title</label>
        <input ref={titleInput} id={titleId} className="input" value={title} maxLength={120} onChange={(event) => setTitle(event.target.value)} />
        <div className="dialog-actions">
          <Button onClick={() => setAction(null)}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!title.trim()}>Save title</Button>
        </div>
      </form>
    </Modal>
    <Confirm title="Delete conversation?" description={`“${conversation.title}” and its messages will be removed from this session.`}
      open={action === 'delete'} onOpenChange={(open) => { if (!open) setAction(null) }}
      action="Delete conversation" onConfirm={onDelete} restoreFocus={restoreFocus} />
  </li>
}
