import { createContext, useContext, useSyncExternalStore } from 'react'
import type { createChatStore } from './chat-store'

export const ChatContext = createContext<ReturnType<typeof createChatStore> | null>(null)

export function useChat() {
  const store = useContext(ChatContext)
  if (!store) throw new Error('ChatProvider is required')
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot)
  return { store, ...state }
}
