import { ChevronDown, FileText } from 'lucide-react'
import type { RefObject } from 'react'
import type { Citation } from '@/lib/api'

export function CitationList({ sources, detailsRef }: {
  sources: Citation[]
  detailsRef: RefObject<HTMLDetailsElement | null>
}) {
  if (!sources.length) return null
  return <details className="sources" ref={detailsRef}>
    <summary><FileText size={15} /> Sources <span className="source-count">{sources.length}</span><ChevronDown size={16} className="source-chevron" /></summary>
    <ol>
      {sources.map((source, index) => <li
        key={JSON.stringify([source.document_id, source.page, source.chunk_index])}
        data-source-index={index} tabIndex={-1}
      >
        <span className="source-number">{index + 1}</span>
        <div className="source-detail">
          <div className="source-name">{source.filename}</div>
          <div className="source-meta">{source.page !== null ? `Page ${source.page} · ` : ''}<span title={source.document_id}>{source.document_id}</span></div>
          {source.excerpt && <p>{source.excerpt}</p>}
        </div>
      </li>)}
    </ol>
  </details>
}
