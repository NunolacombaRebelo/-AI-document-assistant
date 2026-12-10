import { ArrowLeft } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'

import { RibbonField } from '@/components/aurora/RibbonField'

export function AgentsPage() {
  return <div className="page-scroll"><div className="section-page">
    <div className="section-heading"><h1>AI Agents</h1><p>A space for future specialized assistants.</p></div>
    <section className="feature-empty">
      <RibbonField phase="stopped" animate={false} />
      <div className="agents-description">
        <h2>Agents are planned</h2>
        <p>Autonomous and specialized agents will be added in a future release. You can already ask questions about your documents in Aurora Chat.</p>
        <Button asChild><Link to="/"><ArrowLeft size={16} /> Back to AI Chat</Link></Button>
      </div>
    </section>
  </div></div>
}
