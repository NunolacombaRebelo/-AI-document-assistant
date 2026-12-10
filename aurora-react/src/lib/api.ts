import { z } from 'zod'

const count = z.number().int().nonnegative()
const page = count.nullish().transform((value) => value ?? null)

const citationSchema = z.object({
  document_id: z.string(),
  filename: z.string(),
  page,
  chunk_index: count,
  excerpt: z.string(),
})

const askSchema = z.object({
  question: z.string(),
  answer: z.string().nullable().transform((value) => value?.trim() ? value : null),
  citations: z.array(citationSchema),
  mode: z.string(),
  model: z.string().nullable(),
  tokens_used: z.object({ prompt_tokens: count, completion_tokens: count, total_tokens: count }).nullable(),
  reason: z.string().nullable().default(null),
})

const documentSchema = z.object({
  id: z.string(),
  filename: z.string(),
  status: z.enum(['processed', 'error']),
  page_count: count.nullable(),
  created_at: z.iso.datetime({ offset: true }),
  error: z.string().nullable(),
})

const indexSchema = z.object({ document_id: z.string(), chunks_indexed: count, vectors_added: count })
const indexStatusSchema = z.object({
  documents_indexed: count,
  chunks_indexed: count,
  vectors_present: z.boolean(),
  retrieval_mode: z.string(),
  collection: z.string(),
})
const searchSchema = z.object({
  query: z.string(),
  mode: z.string(),
  results: z.array(z.object({
    chunk_id: z.string(), document_id: z.string(), filename: z.string(), page,
    chunk_index: count, text: z.string(), score: z.number(), sources: z.array(z.string()),
  })),
  citations: z.array(citationSchema),
})

const healthSchema = z.object({ status: z.literal('ok') })

export type AskRequest = { question: string; top_k?: number | null }
export type AskResponse = z.output<typeof askSchema>
export type Citation = z.output<typeof citationSchema>
export type DocumentMetadata = z.output<typeof documentSchema>
export type IndexResult = z.output<typeof indexSchema>
export type SearchResponse = z.output<typeof searchSchema>

export const ASK_TIMEOUT_MS = 180_000
export const DEFAULT_TIMEOUT_MS = 30_000
export const HEALTH_TIMEOUT_MS = 8_000

const base = (import.meta.env.DEV || import.meta.env.MODE === 'test'
  ? '/api'
  : import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')

type FailureKind = 'http' | 'timeout' | 'connection' | 'response' | 'aborted'

export class ApiError extends Error {
  constructor(
    readonlyKind: FailureKind,
    status?: number,
    retryAfter?: number,
  ) {
    super('Aurora API request failed')
    this.name = 'ApiError'
    this.kind = readonlyKind
    this.status = status
    this.retryAfter = retryAfter
  }
  readonly kind: FailureKind
  readonly status?: number
  readonly retryAfter?: number
}

function retryDelay(header: string | null, payload: unknown) {
  if (header && /^\d+$/.test(header.trim())) {
    const seconds = Number(header)
    if (Number.isSafeInteger(seconds)) return seconds
  }
  if (header && /^[A-Za-z]{3}, /.test(header)) {
    const date = Date.parse(header)
    if (Number.isFinite(date)) return Math.max(0, Math.ceil((date - Date.now()) / 1000))
  }
  // FastAPI currently puts its provider hint in a controlled suffix in detail.
  if (typeof payload === 'object' && payload !== null && 'detail' in payload && typeof payload.detail === 'string') {
    const seconds = payload.detail.match(/\(retry after (\d+)s\)$/)?.[1]
    if (seconds && Number.isSafeInteger(Number(seconds))) return Number(seconds)
  }
}

async function request<T>(
  path: string,
  schema: z.ZodType<T>,
  options: RequestInit = {},
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  const timeout = new AbortController()
  const timer = setTimeout(() => timeout.abort(), timeoutMs)
  const signal = options.signal ? AbortSignal.any([options.signal, timeout.signal]) : timeout.signal
  try {
    const response = await fetch(base + path, { ...options, signal })
    if (response.headers.get('X-Aurora-Proxy-Error') === 'connection') throw new ApiError('connection')
    const payload: unknown = await response.json().catch(() => null)
    if (signal.aborted) throw new ApiError(timeout.signal.aborted ? 'timeout' : 'aborted')
    if (!response.ok) {
      const retryAfter = response.status === 429 ? retryDelay(response.headers.get('Retry-After'), payload) : undefined
      throw new ApiError('http', response.status, retryAfter)
    }
    const result = schema.safeParse(payload)
    if (!result.success) throw new ApiError('response')
    return result.data
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (timeout.signal.aborted) throw new ApiError('timeout')
    if (options.signal?.aborted) throw new ApiError('aborted')
    throw new ApiError('connection')
  } finally {
    clearTimeout(timer)
  }
}

function json(body: unknown): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export const api = {
  ask: (body: AskRequest, signal?: AbortSignal) => request('/ask', askSchema, { ...json(body), signal }, ASK_TIMEOUT_MS),
  health: (signal?: AbortSignal) => request('/health', healthSchema, { signal }, HEALTH_TIMEOUT_MS),
  documents: (signal?: AbortSignal) => request('/documents', z.object({ documents: z.array(documentSchema) }), { signal }),
  upload: (file: File) => {
    const body = new FormData()
    body.set('file', file)
    return request('/documents', documentSchema, { method: 'POST', body })
  },
  index: (id: string) => request(`/documents/${encodeURIComponent(id)}/index`, indexSchema, { method: 'POST' }),
  indexStatus: (signal?: AbortSignal) => request('/index/status', indexStatusSchema, { signal }),
  search: (query: string) => request('/search', searchSchema, json({ query })),
}

export function apiErrorMessage(error: unknown, operation: 'chat' | 'upload' | 'index' | 'search' | 'read' = 'chat'): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Please try again.'
  if (error.kind === 'timeout') return 'The request exceeded the maximum waiting time. Please try again.'
  if (error.kind === 'connection') return 'Cannot connect to the Aurora backend. Please check the service.'
  if (error.kind === 'response') return 'Aurora received an unexpected response. Please try again.'
  if (error.kind === 'aborted') return 'Aurora stopped waiting for this request.'
  if (operation === 'chat') {
    switch (error.status) {
      case 429:
        return 'The AI service is temporarily busy or has reached a usage limit. Please try again shortly.' +
          (error.retryAfter ? ` Suggested wait: ${error.retryAfter} seconds.` : '')
      case 504: return 'The AI model took too long to respond. Please try again.'
      case 502: return 'The AI service encountered an error while generating the answer.'
      case 503: return 'The AI service is currently unavailable.'
      case 400:
      case 422: return 'Aurora couldn’t accept that question. Try a shorter, non-empty question.'
    }
  }
  if (operation === 'upload' && error.status === 400) return 'The upload was rejected. Choose a non-empty PDF within the server’s upload limit.'
  if (operation === 'index' && error.status === 409) return 'This document has no extractable text to index.'
  if (operation === 'index' && error.status === 404) return 'This document is no longer available. Refresh the document list.'
  return 'Aurora couldn’t complete the request. Please try again.'
}
