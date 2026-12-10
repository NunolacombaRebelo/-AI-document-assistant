import { useRef, useState } from 'react'
import { ArrowUpRight, MessageCircle, Search } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Modal } from '@/components/ui/dialog'
import type { Conversation } from '@/features/chat/state/chat-store'

function matches(conversation: Conversation, query: string) {
  return !query || conversation.title.toLowerCase().includes(query) ||
    conversation.messages.some((item) => {
      const text = item.role === 'user' ? item.content : item.status === 'complete' ? item.response.answer : null
      return text?.toLowerCase().includes(query)
    })
}

export function ConversationSearch({ conversations, onSelect }: {
  conversations: Conversation[]
  onSelect: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState('')
  const results = conversations.filter((conversation) => matches(conversation, query.trim().toLowerCase()))
  const closeOrOpen = (next: boolean) => {
    setOpen(next)
    if (!next) setQuery('')
  }
  function choose(id: string) {
    closeOrOpen(false)
    onSelect(id)
  }
  return <Modal
    title="Search conversations"
    description="Find a title or message from this tab’s session."
    open={open}
    initialFocus={input}
    onOpenChange={closeOrOpen}
    trigger={<Button className="sidebar-action" variant="ghost" aria-label="Search conversations" title="Search conversations"><Search size={17} /><span className="sidebar-label">Search conversations</span></Button>}
  >
    <form role="search" className="search-field" onSubmit={(event) => {
      event.preventDefault()
      if (results[0]) choose(results[0].id)
    }}>
      <Search size={17} aria-hidden="true" />
      <input ref={input} type="search" aria-label="Find conversations" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search this session…" />
    </form>
    <div className="conversation-results">
      {results.length ? <ul>{results.map((item) => <li key={item.id}>
        <Button variant="ghost" onClick={() => choose(item.id)}><MessageCircle size={16} /><span>{item.title}</span><ArrowUpRight size={14} /></Button>
      </li>)}</ul> : <p className="muted">{conversations.length ? 'No matching conversations.' : 'Start a chat to build your history.'}</p>}
    </div>
  </Modal>
}
