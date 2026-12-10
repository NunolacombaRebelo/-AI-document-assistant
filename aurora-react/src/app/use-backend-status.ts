import { useEffect, useState } from 'react'
import { api } from '@/lib/api'

export type BackendStatus = 'checking' | 'online' | 'offline'

export function useBackendStatus(intervalMs = 30_000) {
  const [status, setStatus] = useState<BackendStatus>('checking')

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let controller: AbortController | undefined

    const check = async () => {
      controller?.abort()
      controller = new AbortController()
      try {
        await api.health(controller.signal)
        if (active) setStatus('online')
      } catch {
        // Any failure (connection, timeout, non-ok) means the backend is not reachable.
        if (active) setStatus('offline')
      } finally {
        if (active) timer = setTimeout(check, intervalMs)
      }
    }

    void check()
    return () => {
      active = false
      if (timer) clearTimeout(timer)
      controller?.abort()
    }
  }, [intervalMs])

  return status
}
