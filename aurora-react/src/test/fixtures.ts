import { vi } from 'vitest'

export const doc = {
  id: 'doc-a-12',
  filename: 'Guia de operações.pdf',
  status: 'processed',
  page_count: 5,
  created_at: '2026-10-02T12:00:00Z',
  error: null,
}

export const source = {
  document_id: doc.id,
  filename: doc.filename,
  page: 4,
  chunk_index: 6,
  excerpt: 'Revise the retention policy annually.',
}

export function response(question = 'What is the policy?', text: string | null = 'Review it annually.', reason: string | null = null) {
  return { question, answer: text, citations: text ? [source] : [], mode: 'hybrid', model: 'test-model', tokens_used: null, reason }
}

export function statusFor(count: number) {
  return { documents_indexed: count, chunks_indexed: count * 3, vectors_present: false, retrieval_mode: 'lexical', collection: 'test' }
}

export function json(value: unknown, status = 200, headers?: HeadersInit) {
  return new Response(JSON.stringify(value), { status, headers })
}

export function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

type Handler = (options?: RequestInit) => Response | Promise<Response>
export function mockBackend(handlers: Record<string, Handler> = {}) {
  const ask = vi.fn<Handler>(async () => json(response()))
  const fetch = vi.fn((input: string, options?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace(/^\/api/, '')
    const method = options?.method ?? 'GET'
    const handler = handlers[`${method} ${path}`]
    if (handler) return Promise.resolve(handler(options))
    if (method === 'GET' && path === '/health') return Promise.resolve(json({ status: 'ok' }))
    if (method === 'POST' && path === '/ask') return Promise.resolve(ask(options))
    if (method === 'GET' && path === '/index/status') return Promise.resolve(json(statusFor(1)))
    if (method === 'GET' && path === '/documents') return Promise.resolve(json({ documents: [doc] }))
    return Promise.reject(new Error('Unexpected mocked endpoint'))
  })
  vi.stubGlobal('fetch', fetch)
  return { fetch, ask }
}
