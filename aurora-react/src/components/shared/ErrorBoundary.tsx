import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Button } from '@/components/ui/button'

type Props = { children: ReactNode; label?: string }
type State = { error: Error | null }

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // Log for diagnostics without exposing internals to the user.
    console.error('Aurora UI error:', error, info.componentStack)
  }

  private reset = () => {
    this.setState({ error: null })
  }

  render() {
    if (this.state.error) {
      return <div className="error-boundary" role="alert">
        <span className="error-boundary-icon"><AlertTriangle size={26} /></span>
        <h2>{this.props.label ? `${this.props.label} hit a problem` : 'Something went wrong'}</h2>
        <p className="muted">This part of Aurora ran into an unexpected error. Your documents and history are safe.</p>
        <div className="error-boundary-actions">
          <Button variant="primary" onClick={this.reset}>Try again</Button>
          <Button onClick={() => window.location.reload()}>Reload app</Button>
        </div>
      </div>
    }
    return this.props.children
  }
}
