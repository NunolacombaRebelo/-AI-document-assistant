import { useRef } from 'react'
import { Bot, Files, MessageCircle, Plus, Settings } from 'lucide-react'
import { NavLink, useLocation, useNavigate } from 'react-router'
import { Brand } from '@/components/shared/Brand'
import { Button } from '@/components/ui/button'
import type { Conversation } from '@/features/chat/state/chat-store'
import { useChat } from '@/features/chat/state/use-chat'
import { ConversationSearch } from './ConversationSearch'
import { ConversationRow } from './ConversationRow'

const navItems = [
  { label: 'AI Chat', path: '/', Icon: MessageCircle },
  { label: 'Documents', path: '/documents', Icon: Files },
  { label: 'AI Agents', path: '/agents', Icon: Bot },
]

function dayIndex(timestamp: number) {
  const date = new Date(timestamp)
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86_400_000
}

function groupConversations(sorted: Conversation[]) {
  const today = dayIndex(Date.now())
  const groups = [
    { label: 'Today', items: [] as Conversation[] },
    { label: 'Yesterday', items: [] as Conversation[] },
    { label: 'Previous 7 Days', items: [] as Conversation[] },
    { label: 'Older', items: [] as Conversation[] },
  ]
  for (const item of sorted) {
    const age = today - dayIndex(item.updatedAt)
    groups[age <= 0 ? 0 : age === 1 ? 1 : age <= 7 ? 2 : 3].items.push(item)
  }
  return groups.filter((group) => group.items.length)
}

export function Sidebar({ collapsed = false, onNavigate, closeControl, auroraIdentity }: {
  collapsed?: boolean
  auroraIdentity?: boolean
  onNavigate?: () => void
  closeControl?: React.ReactNode
}) {
  const { store, activeId, conversations } = useChat()
  const newChat = useRef<HTMLButtonElement>(null)
  const navigate = useNavigate()
  const location = useLocation()
  const sorted = conversations.toSorted((left, right) => right.updatedAt - left.updatedAt)

  function openChat(id: string | null) {
    store.select(id)
    if (location.pathname !== '/') void navigate('/')
    onNavigate?.()
  }

  return <div className={collapsed ? 'sidebar-content is-collapsed' : 'sidebar-content'}>
    <div className="sidebar-top"><Brand ribbon={auroraIdentity} />{closeControl}</div>
    <div className="sidebar-actions">
      <Button ref={newChat} className="sidebar-action new-chat" variant="primary" aria-label="New chat" title="New chat" onClick={() => openChat(null)}><Plus size={19} /><span className="sidebar-label">New chat</span></Button>
      <ConversationSearch conversations={sorted} onSelect={openChat} />
    </div>
    <nav className="workspace-nav" aria-label="Workspace">
      {!collapsed && <p className="sidebar-section-label">Workspace</p>}
      {navItems.map(({ label, path, Icon }) => <NavLink key={path} to={path} end title={label} aria-label={label} className="sidebar-link" onClick={onNavigate}>
        <Icon size={17} /><span className="sidebar-label">{label}</span>
      </NavLink>)}
    </nav>
    <div className="history-area">
      {!collapsed && <section aria-label="Conversation history">
        <h2 className="sidebar-section-label">Conversations</h2>
        {!sorted.length && <p className="history-empty">New chats appear here.</p>}
        {groupConversations(sorted).map((group) => <div className="history-group" key={group.label}>
          <h3>{group.label}</h3>
          <ul>{group.items.map((item) => <ConversationRow key={item.id} conversation={item}
            active={activeId === item.id && location.pathname === '/'} onSelect={() => openChat(item.id)}
            onRename={(title) => store.rename(item.id, title)} onDelete={() => store.remove(item.id)} onRestoreFocus={() => newChat.current?.focus()} />)}</ul>
        </div>)}
      </section>}
    </div>
    <div className="sidebar-footer">
      <NavLink to="/settings" aria-label="Settings" title="Settings" className="sidebar-link" onClick={onNavigate}><Settings size={17} /><span className="sidebar-label">Settings</span></NavLink>
      {!collapsed && <p><span className="local-dot" /> Local session</p>}
    </div>
  </div>
}
