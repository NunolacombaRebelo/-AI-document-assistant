import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ErrorBoundary } from '@/components/shared/ErrorBoundary'

function Throwing(): null {
  throw new Error('boom')
}

describe('ErrorBoundary', () => {
  it('renders a recoverable fallback when a child throws', () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    render(
      <ErrorBoundary>
        <Throwing />
      </ErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toBeVisible()
    expect(screen.getByText('Something went wrong')).toBeVisible()
    expect(screen.getByText(/unexpected error/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Reload app' })).toBeEnabled()
    consoleError.mockRestore()
  })

  it('renders children normally when nothing throws', () => {
    render(
      <ErrorBoundary>
        <p>children ok</p>
      </ErrorBoundary>,
    )
    expect(screen.getByText('children ok')).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
