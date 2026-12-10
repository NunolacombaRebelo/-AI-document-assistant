import { Monitor, Moon, Sun, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useTheme, type Theme } from '@/app/theme-context'
import { Confirm } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { useChat } from '@/features/chat/state/use-chat'

const options = [
  { value: 'system', label: 'System', Icon: Monitor },
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
] satisfies { value: Theme; label: string; Icon: typeof Monitor }[]

export function SettingsPage() {
  const { theme, setTheme } = useTheme()
  const { conversations, store } = useChat()
  const [confirm, setConfirm] = useState(false)
  const [notice, setNotice] = useState('')

  return <div className="page-scroll"><div className="section-page">
    <div className="section-heading"><h1>Settings</h1><p>Manage your workspace preferences and this tab’s conversations.</p></div>
    <section className="settings-section" aria-labelledby="appearance-title">
      <h2 id="appearance-title">Appearance</h2>
      <p className="muted">Choose a theme for Aurora.</p>
      <fieldset className="theme-options">
        <legend className="sr-only">Color theme</legend>
        {options.map(({ value, label, Icon }) => <label key={value} data-selected={theme === value}>
          <input type="radio" name="theme" value={value} checked={theme === value} onChange={() => setTheme(value)} />
          <span className="theme-preview" data-theme={value} aria-hidden="true"><i /><b /></span>
          <span className="theme-caption"><Icon size={16} aria-hidden="true" />{label}</span>
        </label>)}
      </fieldset>
    </section>
    <section className="settings-section" aria-labelledby="session-title">
      <h2 id="session-title">Local conversation history</h2>
      <p className="muted">This tab holds {conversations.length} {conversations.length === 1 ? 'conversation' : 'conversations'}. Reloading or closing it clears chats and drafts. Each question is sent on its own.</p>
      <Confirm title="Clear local chat history?" description="This removes all conversations and drafts from this tab."
        open={confirm} onOpenChange={setConfirm} action="Clear history"
        onConfirm={() => {
          store.clear()
          setNotice('Local chat history cleared.')
        }}
        trigger={<Button className="clear-history"><Trash2 size={16} /> Clear history</Button>} />
      <p className="settings-notice" role="status">{notice}</p>
    </section>
  </div></div>
}
