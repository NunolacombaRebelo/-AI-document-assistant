import type { Element, ElementContent, Root } from 'hast'
import type { Citation } from '@/lib/api'

export function uniqueSources(citations: Citation[]) {
  const seen = new Set<string>()
  return citations.filter((source) => {
    const key = JSON.stringify([source.document_id, source.page, source.page === null ? source.chunk_index : null])
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

export function rehypeSourceMarkers(sources: Citation[]) {
  // This transform runs on HAST, after Markdown syntax has been parsed.
  const lookup = new Map<string, number | null>()
  sources.forEach((source, index) => {
    if (!source.page) return
    const key = JSON.stringify([source.filename, source.page])
    lookup.set(key, lookup.has(key) ? null : index)
  })

  function markText(child: ElementContent): ElementContent[] {
    if (child.type === 'element' && !['a', 'code', 'pre'].includes(child.tagName)) {
      child.children = child.children.flatMap(markText)
    }
    if (child.type !== 'text') return [child]
    const pieces: ElementContent[] = []
    let cursor = 0
    for (const match of child.value.matchAll(/\[doc:([^\]\r\n]+?)\s+p:([1-9]\d{0,8})\]/g)) {
      const sourceIndex = lookup.get(JSON.stringify([match[1].trim(), Number(match[2])]))
      if (sourceIndex === undefined || sourceIndex === null) continue
      if (match.index > cursor) pieces.push({ type: 'text', value: child.value.slice(cursor, match.index) })
      const marker: Element = {
        type: 'element',
        tagName: 'span',
        properties: { dataAuroraCitation: String(sourceIndex) },
        children: [{ type: 'text', value: match[0] }],
      }
      pieces.push(marker)
      cursor = match.index + match[0].length
    }
    if (!cursor) return [child]
    if (cursor < child.value.length) pieces.push({ type: 'text', value: child.value.slice(cursor) })
    return pieces
  }

  return (tree: Root) => {
    for (const node of tree.children) {
      if (node.type === 'element') markText(node)
    }
  }
}
