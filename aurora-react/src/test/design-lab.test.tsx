import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import App from '@/App'
import { DesignLab } from '@/features/design-lab/DesignLab'
import { orbStates } from '@/components/aurora/orb-states'
import { mockBackend } from './fixtures'

function renderLab() {
  return render(<MemoryRouter initialEntries={['/design-lab']}><DesignLab /></MemoryRouter>)
}

const input = () => screen.getByRole('textbox', { name: 'Ask about your documents' })
const statePanel = () => within(screen.getByRole('group', { name: 'Orb states' }))
const selectState = (name: string) => statePanel().getByRole('button', { name: new RegExp(`^${name}$`, 'i') })

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('Living Intelligence design lab', () => {
  it('previews all six Orb states with a single selected control', async () => {
    const user = userEvent.setup()
    const { container } = renderLab()
    const orb = container.querySelector('.lab-orb')
    const ribbon = orb?.querySelector('.lab-orb-front')
    expect(ribbon).toBeInTheDocument()
    expect(selectState('idle')).toHaveAttribute('aria-pressed', 'true')

    for (const state of orbStates) {
      await user.click(selectState(state))
      expect(orb).toHaveAttribute('data-orb-state', state)
      expect(container.querySelector('.lab-orb-front')).toBe(ribbon)
      expect(container.querySelector('.lab-body')).toHaveAttribute('data-orb-phase', state)
      expect(orb).toHaveAttribute('aria-hidden', 'true')
      expect(statePanel().getAllByRole('button', { pressed: true })).toEqual([selectState(state)])
    }
    expect(screen.getByText('Generation stopped')).toBeVisible()
  })

  it('responds to composer focus and keyboard-activated suggestions', async () => {
    const user = userEvent.setup()
    renderLab()
    const suggestion = screen.getByRole('button', { name: /summarize a document/i })
    suggestion.focus()
    await user.keyboard('{Enter}')
    expect(input()).toHaveFocus()
    expect(input()).toHaveValue('Summarize the main points of my documents.')
    expect(selectState('focused')).toHaveAttribute('aria-pressed', 'true')
    await user.clear(input())
    await user.type(input(), 'First line{Shift>}{Enter}{/Shift}Second line')
    expect(input()).toHaveValue('First line\nSecond line')
    await user.tab()
    expect(selectState('idle')).toHaveAttribute('aria-pressed', 'true')
  })

  it('guards IME composition and simulates completion without network', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    renderLab()
    const box = input()
    fireEvent.change(box, { target: { value: 'First line\nSecond line' } })

    const composer = screen.getByRole('form', { name: 'Preview composer' })
    fireEvent.compositionStart(box)
    expect(composer).toHaveAttribute('data-composing', 'true')
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true })
    expect(screen.queryByRole('button', { name: 'Stop generating' })).not.toBeInTheDocument()
    fireEvent.compositionEnd(box)
    expect(composer).toHaveAttribute('data-composing', 'false')
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(screen.getByRole('button', { name: 'Stop generating' })).toBeVisible()
    expect(screen.getByRole('status')).toHaveTextContent('Aurora is thinking')
    await act(() => vi.advanceTimersByTimeAsync(2200))
    expect(screen.getByRole('status')).toHaveTextContent('Response ready')
    expect(screen.getByRole('status')).toHaveTextContent(/First line Second line/)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('cancels the timer when stopped and retries the original prompt', async () => {
    vi.useFakeTimers()
    renderLab()
    const box = input()
    fireEvent.change(box, { target: { value: 'Preview this question' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    fireEvent.click(screen.getByRole('button', { name: 'Stop generating' }))
    await act(() => vi.advanceTimersByTimeAsync(3000))
    expect(screen.getByRole('status')).toHaveTextContent('Generation stopped')
    expect(screen.getByRole('status')).toHaveTextContent('Preview this question')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(screen.getByRole('status')).toHaveTextContent('Aurora is thinking')
    await act(() => vi.advanceTimersByTimeAsync(2200))
    expect(screen.getByRole('status')).toHaveTextContent('Response ready')
  })

  it('keeps the send and stop control mounted and preserves a manually selected error', async () => {
    vi.useFakeTimers()
    renderLab()
    fireEvent.change(input(), { target: { value: 'Preview the workspace' } })
    const button = screen.getByRole('button', { name: 'Send preview prompt' })
    button.focus()
    fireEvent.click(button)
    expect(screen.getByRole('button', { name: 'Stop generating' })).toBe(button)
    expect(button).toHaveFocus()
    fireEvent.click(selectState('error'))
    await act(() => vi.advanceTimersByTimeAsync(3000))
    expect(screen.getByRole('status')).toHaveTextContent('Preview failed')
    expect(selectState('error')).toHaveAttribute('aria-pressed', 'true')
  })

  it('refits a draft when a narrower composer wraps the text', () => {
    let resize: (() => void) | undefined
    class ComposerResizeObserver {
      constructor(callback: () => void) {
        resize = callback
      }
      observe() {}
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', ComposerResizeObserver)
    renderLab()
    const box = input()
    let width = 500
    let contentHeight = 42
    Object.defineProperties(box, {
      offsetWidth: { get: () => width },
      scrollHeight: { get: () => contentHeight },
    })
    fireEvent.change(box, { target: { value: 'A short draft that wraps on a narrow screen.' } })
    expect(box.style.height).toBe('42px')
    width = 300
    contentHeight = 64
    act(() => resize?.())
    expect(box.style.height).toBe('64px')
  })

  it('uses a static Orb when reduced motion is requested or the document is hidden', () => {
    let reduced = true
    let visibility: DocumentVisibilityState = 'visible'
    let changePreference: (() => void) | undefined

    vi.stubGlobal('matchMedia', (query: string) => ({
      media: query,
      get matches() { return query === '(prefers-reduced-motion: reduce)' && reduced },
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: (_type: string, listener: EventListenerOrEventListenerObject | null) => {
        if (query === '(prefers-reduced-motion: reduce)') changePreference = listener as () => void
      },
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }))
    vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility)
    const { container } = renderLab()
    const orb = container.querySelector('.lab-orb')
    expect(orb).toHaveAttribute('data-animated', 'false')

    reduced = false
    act(() => changePreference?.())
    expect(orb).toHaveAttribute('data-animated', 'true')

    visibility = 'hidden'
    fireEvent(document, new Event('visibilitychange'))
    expect(orb).toHaveAttribute('data-animated', 'false')
  })

  it('switches both preview themes without changing workspace settings', async () => {
    const user = userEvent.setup()
    localStorage.setItem('aurora.theme', 'light')
    const { container } = renderLab()
    const lab = container.querySelector('.design-lab')
    const light = screen.getByRole('button', { name: 'Light theme' })
    const dark = screen.getByRole('button', { name: 'Dark theme' })
    expect(dark).toHaveAttribute('aria-pressed', 'true')
    await user.click(light)
    expect(lab).toHaveAttribute('data-lab-theme', 'light')
    expect(light).toHaveAttribute('aria-pressed', 'true')
    await user.click(dark)
    expect(lab).toHaveAttribute('data-lab-theme', 'dark')
    expect(localStorage.getItem('aurora.theme')).toBe('light')
  })

  it('provides a collapsible sidebar and a keyboard-dismissible navigation drawer', async () => {
    const user = userEvent.setup()
    renderLab()
    await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toHaveAttribute('aria-expanded', 'false')
    const trigger = screen.getByRole('button', { name: 'Open navigation' })
    trigger.focus()
    await user.keyboard('{Enter}')
    const drawer = screen.getByRole('dialog', { name: 'Workspace navigation' })
    expect(within(drawer).getByRole('button', { name: 'Close navigation' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })

  it('loads the lab directly without using the API and can return to the existing routes', async () => {
    window.history.replaceState(null, '', '/design-lab')
    const { fetch } = mockBackend()
    const user = userEvent.setup()
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Ask your documents.' })).toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
    await user.click(screen.getByRole('link', { name: 'Exit design lab' }))
    expect(await screen.findByRole('heading', { name: 'What can we find today?' })).toBeVisible()
    const nav = screen.getByRole('navigation', { name: 'Workspace' })
    await user.click(within(nav).getByRole('link', { name: 'Documents' }))
    expect(await screen.findByRole('heading', { name: 'Documents' })).toBeVisible()
  })
})
