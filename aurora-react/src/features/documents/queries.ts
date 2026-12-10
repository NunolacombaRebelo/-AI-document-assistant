import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export const indexStatusKey = ['index-status'] as const
export const documentsKey = ['documents'] as const

export function useIndexStatus() {
  return useQuery({
    queryKey: indexStatusKey,
    queryFn: ({ signal }) => api.indexStatus(signal),
    staleTime: 15_000,
  })
}
