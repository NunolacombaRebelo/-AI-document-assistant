import { api, apiErrorMessage, type AskResponse } from '@/lib/api'

export type UserMessage = { id: string; role: 'user'; content: string; createdAt: number }
export type AssistantMessage = {
  id: string
  role: 'assistant'
  createdAt: number
  replyTo: string
} & ({ status: 'pending' } | { status: 'complete'; response: AskResponse } | { status: 'failed'; error: string } | { status: 'stopped' })

export type ScrollPosition = number | 'latest'

export type Message = UserMessage | AssistantMessage
export type Conversation = {
  id: string
  title: string
  createdAt: number
  updatedAt: number
  currentReplyId: string
  messages: Message[]
}

type ChatState = { activeId: string | null; conversations: Conversation[] }

function initialTitle(question: string) {
  const characters = Array.from(question.trim().replace(/\s+/g, ' '))
  return characters.length > 55 ? characters.slice(0, 54).join('') + '…' : characters.join('')
}

export function createChatStore() {
  let state: ChatState = { activeId: null, conversations: [] }
  const listeners = new Set<() => void>()
  const requests = new Map<string, AbortController>()
  const drafts = new Map<string | null, string>()
  const scrollPositions = new Map<string, ScrollPosition>()

  function update(next: ChatState) {
    state = next
    listeners.forEach((listen) => listen())
  }

  function updateConversation(id: string, change: (conversation: Conversation) => Conversation) {
    update({ ...state, conversations: state.conversations.map((item) => item.id === id ? change(item) : item) })
  }

  function replaceAssistant(id: string, message: AssistantMessage) {
    updateConversation(id, (conversation) => ({
      ...conversation,
      messages: conversation.messages.map((item) => item.id === message.id ? message : item),
    }))
  }

  async function ask(id: string, assistant: AssistantMessage, question: string, controller: AbortController) {
    let outcome: AssistantMessage | undefined
    try {
      const response = await api.ask({ question }, controller.signal)
      outcome = { ...assistant, status: 'complete', response }
    } catch (error) {
      outcome = { ...assistant, status: 'failed', error: apiErrorMessage(error) }
    } finally {
      // A removed conversation no longer owns this request or its result.
      if (requests.get(id) === controller) {
        requests.delete(id)
        if (outcome) replaceAssistant(id, outcome)
      }
    }
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    getSnapshot: () => state,
    select(id: string | null) {
      if (id === null || state.conversations.some((item) => item.id === id)) update({ ...state, activeId: id })
    },
    rename(id: string, title: string) {
      const cleaned = title.trim()
      if (cleaned) updateConversation(id, (item) => ({ ...item, title: cleaned }))
    },
    remove(id: string) {
      const request = requests.get(id)
      requests.delete(id)
      request?.abort()
      drafts.delete(id)
      scrollPositions.delete(id)
      update({
        activeId: state.activeId === id ? null : state.activeId,
        conversations: state.conversations.filter((item) => item.id !== id),
      })
    },
    clear() {
      const pending = [...requests.values()]
      requests.clear()
      pending.forEach((request) => request.abort())
      drafts.clear()
      scrollPositions.clear()
      update({ activeId: null, conversations: [] })
    },
    dispose() {
      // On unmount, ignore any later transport result, even if the server keeps working.
      const pending = [...requests.values()]
      requests.clear()
      pending.forEach((request) => request.abort())
    },
    getDraft: (id: string | null) => drafts.get(id) ?? '',
    saveDraft(id: string | null, content: string) {
      if (content) drafts.set(id, content)
      else drafts.delete(id)
    },
    getScroll: (id: string) => scrollPositions.get(id),
    saveScroll(id: string, top: ScrollPosition) { scrollPositions.set(id, top) },
    submit(activeId: string | null, question: string) {
      if (!question.trim() || activeId !== state.activeId || (activeId && requests.has(activeId))) return false
      const id = activeId ?? crypto.randomUUID()
      const createdAt = Date.now()
      const user: UserMessage = { id: crypto.randomUUID(), role: 'user', content: question, createdAt }
      const assistant: AssistantMessage = {
        id: crypto.randomUUID(), role: 'assistant', status: 'pending', createdAt, replyTo: user.id,
      }
      const controller = new AbortController()
      requests.set(id, controller)
      drafts.delete(activeId)
      if (activeId === null) {
        update({
          activeId: id,
          conversations: [...state.conversations, {
            id, title: initialTitle(question), createdAt, updatedAt: createdAt, currentReplyId: assistant.id, messages: [user, assistant],
          }],
        })
      } else {
        updateConversation(id, (item) => ({ ...item, updatedAt: createdAt, currentReplyId: assistant.id, messages: [...item.messages, user, assistant] }))
      }
      void ask(id, assistant, question, controller)
      return true
    },
    retry(id: string, messageId: string) {
      if (requests.has(id)) return
      const messages = state.conversations.find((item) => item.id === id)?.messages
      const message = messages?.find((item) => item.id === messageId)
      if (message?.role !== 'assistant' || (message.status !== 'failed' && message.status !== 'stopped')) return
      const question = messages?.find((item) => item.id === message.replyTo)
      if (question?.role !== 'user') return
      const controller = new AbortController()
      const pending: AssistantMessage = {
        id: message.id, role: 'assistant', createdAt: message.createdAt, replyTo: question.id, status: 'pending',
      }
      requests.set(id, controller)
      updateConversation(id, (conversation) => ({
        ...conversation,
        currentReplyId: pending.id,
        messages: conversation.messages.map((item) => item.id === pending.id ? pending : item),
      }))
      void ask(id, pending, question.content, controller)
    },
    abort(id: string) {
      const controller = requests.get(id)
      if (!controller) return
      // Drop ownership immediately so the in-flight (now aborted) transport result is discarded,
      // and the user can submit a new request without waiting for the rejection to settle.
      requests.delete(id)
      controller.abort()
      const conversation = state.conversations.find((item) => item.id === id)
      const pending = conversation?.messages.find((item) => item.role === 'assistant' && item.status === 'pending')
      if (pending) replaceAssistant(id, { ...pending, status: 'stopped' })
    },
  }
}
