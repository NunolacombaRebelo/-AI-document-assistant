import { AuroraGlyph } from '@/components/aurora/AuroraOrb'

export function AuroraMark({ className }: { className?: string }) {
  return <span className={['aurora-mark', className].filter(Boolean).join(' ')} aria-hidden="true">
    <span className="aurora-star"><i /></span>
  </span>
}

export function Brand({ ribbon = false }: { ribbon?: boolean }) {
  return <div className="brand">
    {ribbon ? <span className="aurora-mark ribbon-mark"><AuroraGlyph size={24} /></span> : <AuroraMark />}
    <span><span className="brand-name">Aurora</span><span className="brand-detail">Document AI</span></span>
  </div>
}
