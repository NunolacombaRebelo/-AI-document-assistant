import { useEffect, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { Button } from '@/components/ui/button'

export function CopyButton({ text, label, showLabel = false }: { text: string; label: string; showLabel?: boolean }) {
  const [feedback, setFeedback] = useState('')
  useEffect(() => {
    if (!feedback) return
    const timer = window.setTimeout(() => setFeedback(''), 1800)
    return () => window.clearTimeout(timer)
  }, [feedback])

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setFeedback('Copied')
    } catch {
      setFeedback('Copy unavailable')
    }
  }

  return <span className="copy-action">
    <Button size={showLabel ? 'compact' : 'icon'} variant="ghost" aria-label={label} title={label} onClick={() => void copy()}>
      {feedback === 'Copied' ? <Check size={15} /> : <Copy size={15} />}
      {showLabel && (feedback || 'Copy')}
    </Button>
    <span role="status" className={!showLabel && feedback ? 'copy-feedback' : 'sr-only'}>{feedback}</span>
  </span>
}
