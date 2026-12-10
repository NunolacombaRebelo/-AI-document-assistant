import { useEffect, useState, type ReactNode } from 'react'
import { ChatContext } from './use-chat'
import { createChatStore } from './chat-store'

export function ChatProvider({ children }: { children: ReactNode }) {
  const [store] = useState(createChatStore)
  useEffect(() => store.dispose, [store])
  return <ChatContext.Provider value={store}>{children}</ChatContext.Provider>
}
