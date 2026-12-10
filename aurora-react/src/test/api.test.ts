import { expect, it, vi } from 'vitest'
import { api, apiErrorMessage } from '@/lib/api'
import { json } from './fixtures'

function waitUntilAborted() {
  return vi.fn((_input: string, options?: RequestInit) => new Promise<Response>((_resolve, reject) => {
    options?.signal?.addEventListener('abort', () => reject(new DOMException('Request aborted', 'AbortError')), { once: true })
  }))
}

it.each([
  ['ask', 180_000, () => api.ask({ question: 'Question' })],
  ['documents', 30_000, () => api.documents()],
  ['index status', 30_000, () => api.indexStatus()],
  ['search', 30_000, () => api.search('policy')],
])('applies the %s timeout after %d ms and reports it safely', async (_operation, ms, call) => {
  vi.useFakeTimers()
  const fetch = waitUntilAborted()
  vi.stubGlobal('fetch', fetch)
  const result = call().catch(apiErrorMessage)
  const signal = fetch.mock.calls[0][1]?.signal
  await vi.advanceTimersByTimeAsync(ms - 1)
  expect(signal?.aborted).toBe(false)
  await vi.advanceTimersByTimeAsync(1)
  expect(signal?.aborted).toBe(true)
  expect(await result).toBe('The request exceeded the maximum waiting time. Please try again.')
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('keeps caller abort separate from a timeout', async () => {
  vi.stubGlobal('fetch', waitUntilAborted())
  const controller = new AbortController()
  const result = api.ask({ question: 'Question' }, controller.signal).catch((error: unknown) => error)
  controller.abort()
  expect(await result).toMatchObject({ kind: 'aborted' })
})

it('extracts FastAPI’s Retry-After suffix without sending raw details to the UI', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json({ detail: 'LLM provider error: vendor message (retry after 23s)' }, 429)))
  const message = await api.ask({ question: 'Question' }).catch(apiErrorMessage)
  expect(message).toMatch(/Suggested wait: 23 seconds/)
  expect(message).not.toMatch(/vendor message/)
})

it('reports malformed successful responses and proxy connection failures separately', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(json({ answer: 'unvalidated result' }))
    .mockResolvedValueOnce(new Response(null, { status: 503, headers: { 'X-Aurora-Proxy-Error': 'connection' } }))
  vi.stubGlobal('fetch', fetch)
  await expect(api.ask({ question: 'Question' })).rejects.toMatchObject({ kind: 'response' })
  await expect(api.ask({ question: 'Question' })).rejects.toMatchObject({ kind: 'connection' })
})
