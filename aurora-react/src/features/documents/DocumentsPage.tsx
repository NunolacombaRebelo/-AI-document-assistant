import { Database, FileSearch, FileText, Layers3, LoaderCircle } from 'lucide-react'
import { useMutation, useMutationState, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { api, apiErrorMessage, type IndexResult } from '@/lib/api'
import { documentsKey, indexStatusKey, useIndexStatus } from './queries'
import { UploadForm } from './UploadForm'
import { DocumentSearch } from './DocumentSearch'

const indexMutationKey = ['index-document'] as const
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })

export function DocumentsPage() {
  const { data, error, isPending, refetch } = useQuery({
    queryKey: documentsKey,
    queryFn: ({ signal }) => api.documents(signal),
  })
  const index = useIndexStatus()
  const queryClient = useQueryClient()
  const { mutate: runIndex } = useMutation({
    mutationKey: indexMutationKey,
    mutationFn: api.index,
    retry: false,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: indexStatusKey }),
  })
  const indexOperations = useMutationState({
    filters: { mutationKey: indexMutationKey, exact: true },
    select: ({ state }) => ({
      id: state.variables, status: state.status, error: state.error, result: state.data as IndexResult | undefined,
    }),
  })
  const anyIndexing = indexOperations.some((item) => item.status === 'pending')
  const documents = data?.documents ?? []

  return <div className="page-scroll"><div className="section-page documents-page">
    <div className="section-heading"><h1>Documents</h1><p>Upload, index, and search the PDFs Aurora uses to answer questions.</p></div>
    <div className="document-workspace">
      <UploadForm />
      <section className="library-section" aria-labelledby="library-heading">
        <div className="section-row">
          <h2 id="library-heading">Document library</h2>
          {index.data && <span className="library-count"><Database size={14} /> {`${index.data.documents_indexed} indexed \u00b7 ${index.data.chunks_indexed} passages`}</span>}
          {index.isError && <Button variant="ghost" size="compact" onClick={() => void index.refetch()}>Retry index status</Button>}
        </div>
        {isPending && <p className="library-state" role="status"><LoaderCircle className="spinner" size={18} /> Loading documents…</p>}
        {error && <div className="library-state">
          <p role="alert">{apiErrorMessage(error, 'read')}</p>
          <Button size="compact" onClick={() => void refetch()}>Refresh documents</Button>
        </div>}
        {!isPending && !error && documents.length === 0 && <div className="library-state"><FileText size={19} /><div><strong>No documents yet</strong><p className="muted">Upload a PDF to start your library.</p></div></div>}
        {!!documents.length && <ul className="document-list">
          {documents.map((document) => {
            const operation = indexOperations.findLast((item) => item.id === document.id)
            const result = operation?.result
            const indexing = operation?.status === 'pending'
            return <li className="document-row" key={document.id}>
              <span className="document-icon"><FileText size={19} /></span>
              <div className="document-info">
                <h3>{document.filename}</h3>
                <p>{document.status === 'error' ? 'Extraction failed' : 'Text extracted'}
                  {document.page_count !== null && ` \u00b7 ${document.page_count} ${document.page_count === 1 ? 'page' : 'pages'}`}
                  {' \u00b7 '}{dateFormat.format(new Date(document.created_at))}</p>
                {document.error && <p className="danger-text">{document.error}</p>}
                <span className="document-id">ID {document.id}</span>
                {result && <p className="index-success" role="status">{`${result.chunks_indexed} passages indexed \u00b7 ${result.vectors_added} vectors added`}</p>}
                {operation?.error && <p role="alert" className="danger-text">{apiErrorMessage(operation.error, 'index')}</p>}
              </div>
              {document.status === 'processed' && <Button size="compact" disabled={anyIndexing} aria-label={`Index ${document.filename}`}
                onClick={() => {
                  if (queryClient.isMutating({ mutationKey: indexMutationKey })) return
                  runIndex(document.id)
                }}>
                {indexing ? <LoaderCircle className="spinner" size={15} /> : <Layers3 size={15} />}
                {indexing ? 'Indexing…' : result ? 'Reindex' : 'Index'}
              </Button>}
            </li>
          })}
        </ul>}
      </section>
      <section className="library-section" aria-labelledby="search-heading">
        <div className="section-row"><h2 id="search-heading"><FileSearch size={20} /> Search document content</h2></div>
        <DocumentSearch />
      </section>
    </div>
  </div></div>
}
