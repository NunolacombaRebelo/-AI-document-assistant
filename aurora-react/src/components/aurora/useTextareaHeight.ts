import { useLayoutEffect, type RefObject } from 'react'

export function useTextareaHeight(ref: RefObject<HTMLTextAreaElement | null>, value: string) {
  useLayoutEffect(() => {
    const field = ref.current
    if (!field || globalThis.CSS?.supports?.('field-sizing', 'content')) return

    function fit(textarea: HTMLTextAreaElement) {
      textarea.style.height = 'auto'
      textarea.style.height = `${textarea.scrollHeight}px`
    }

    fit(field)
    if (typeof ResizeObserver === 'undefined') return
    let width = field.offsetWidth
    const observer = new ResizeObserver(() => {
      if (width === field.offsetWidth) return
      width = field.offsetWidth
      fit(field)
    })
    observer.observe(field)
    return () => observer.disconnect()
  }, [ref, value])
}
