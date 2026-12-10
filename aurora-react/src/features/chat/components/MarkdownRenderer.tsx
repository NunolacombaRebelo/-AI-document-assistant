import { Children, isValidElement, memo, type ReactNode } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { CopyButton } from '@/components/shared/CopyButton'
import type { Citation } from '@/lib/api'
import { rehypeSourceMarkers } from './citations'

function CodeBlock({ children }: { children: ReactNode }) {
  const first = Children.toArray(children)[0]
  const node = isValidElement<{ className?: string; children?: ReactNode }>(first) ? first : null
  const language = node?.props.className?.match(/(?:^|\s)language-([^\s]+)/)?.[1]
  const text = typeof node?.props.children === 'string' ? node.props.children.replace(/\n$/, '') : ''
  return <div className="code-block">
    <div className="code-header"><span>{language || 'Code'}</span><CopyButton text={text} label="Copy code" showLabel /></div>
    <pre tabIndex={0} aria-label={language ? `${language} code` : 'Code block'}>{children}</pre>
  </div>
}

export const MarkdownRenderer = memo(function MarkdownRenderer({ content, sources, onSource }: {
  content: string
  sources: Citation[]
  onSource: (index: number) => void
}) {
  const components: Components = {
    a: ({ href, children }) => href
      ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
      : <span>{children}</span>,
    pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
    table: ({ children }) => <div className="table-scroll" role="region" tabIndex={0} aria-label="Response table"><table>{children}</table></div>,
    img: ({ alt }) => alt ? <span>{alt}</span> : null,
    input: ({ checked }) => <input type="checkbox" checked={checked} disabled aria-label="Task status" />,
    span: ({ node, children }) => {
      const sourceIndex = node?.properties.dataAuroraCitation
      if (typeof sourceIndex !== 'string') return <span>{children}</span>
      const index = Number(sourceIndex)
      const source = sources[index]
      if (!source) return <span>{children}</span>
      const description = `Source ${index + 1}: ${source.filename}, page ${source.page}`
      return <button className="citation-chip" type="button" title={description} aria-label={description} onClick={() => onSource(index)}>{index + 1}</button>
    },
  }
  return <div className="markdown">
    <Markdown skipHtml remarkPlugins={[remarkGfm]} rehypePlugins={[[rehypeSourceMarkers, sources]]} components={components}>{content}</Markdown>
  </div>
})
