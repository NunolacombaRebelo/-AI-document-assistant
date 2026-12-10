import { useMutation } from '@tanstack/react-query'
import { LoaderCircle, Search } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { api, apiErrorMessage } from '@/lib/api'

export function DocumentSearch() {
  const [query, setQuery] = useState('')
  const search = useMutation({ mutationFn: api.search, retry: false })
  return <>
    <form className="document-search" role="search" aria-label="Search indexed content" onSubmit={(event) => {
      event.preventDefault()
      if (!search.isPending && query.trim()) search.mutate(query.trim())
    }}>
      <div className="search-field">
        <Search size={17} aria-hidden="true" />
        <input type="search" name="query" autoComplete="off" aria-label="Search indexed documents" placeholder="Find a term or topic…" value={query} onChange={(event) => setQuery(event.target.value)} />
      </div>
      <Button type="submit" disabled={!query.trim() || search.isPending}>
        {search.isPending && <LoaderCircle className="spinner" size={15} />}
        {search.isPending ? 'Searching…' : 'Search'}
      </Button>
    </form>
    {search.error && <p role="alert" className="danger-text search-result-state">{apiErrorMessage(search.error, 'search')}</p>}
    {search.data && <div className="search-result-state">
      <p className="muted" role="status">{search.data.results.length
        ? `${search.data.results.length} matching ${search.data.results.length === 1 ? 'passage' : 'passages'} for “${search.data.query}”`
        : `No matching passages for “${search.data.query}”.`}</p>
      {!!search.data.results.length && <ul className="search-results">
        {search.data.results.map((result) => <li key={result.chunk_id}>
          <h3>{result.filename}</h3>
          {result.page !== null && <p className="muted">Page {result.page}</p>}
          <p>{result.text}</p>
        </li>)}
      </ul>}
    </div>}
  </>
}
