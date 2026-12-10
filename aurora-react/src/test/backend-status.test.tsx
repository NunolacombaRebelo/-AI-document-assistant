import { act, renderHook, waitFor } from '@testing-library/react'
import { expect, it } from 'vitest'
import { useBackendStatus } from '@/app/use-backend-status'
import { deferred, json, mockBackend } from './fixtures'

it('starts checking, then reports online once the backend responds', async () => {
  const first = deferred<Response>()
  mockBackend({ 'GET /health': () => first.promise })
  const { result, unmount } = renderHook(() => useBackendStatus(50))
  expect(result.current).toBe('checking')
  await act(async () => { first.resolve(json({ status: 'ok' })) })
  await waitFor(() => expect(result.current).toBe('online'))
  unmount()
})

it('reports offline when the backend is unreachable, then recovers to online', async () => {
  let reachable = false
  mockBackend({ 'GET /health': () => (reachable ? json({ status: 'ok' }) : json({ status: 'ok' }, 503)) })
  const { result, unmount } = renderHook(() => useBackendStatus(50))
  await waitFor(() => expect(result.current).toBe('offline'))
  reachable = true
  await waitFor(() => expect(result.current).toBe('online'), { timeout: 3000 })
  unmount()
})
