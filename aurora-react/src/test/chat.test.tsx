import { StrictMode } from 'react'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '@/App'
import { deferred, json, mockBackend, response, source, statusFor } from './fixtures'

const input = () => screen.getByRole('textbox', { name: 'Ask about your documents' })
const send = () => screen.getByRole('button', { name: 'Send message' })
const orbPhase = () => document.querySelector('.aurora-chat')?.getAttribute('data-orb-phase')
const thread = () => within(screen.getByRole('log', { name: 'Conversation messages' }))

function launch() {
  return render(<StrictMode><App /></StrictMode>)
}

async function enter(question: string) {
  const user = userEvent.setup()
  await user.type(input(), question)
  await user.click(send())
}

beforeEach(() => window.history.replaceState(null, '', '/'))

describe('chat interaction', () => {
  it('pauses and resumes the welcome ribbon by keyboard', async () => {
    mockBackend()
    const user = userEvent.setup()
    launch()
    const toggle = screen.getByRole('button', { name: 'Pause ribbon animation' })
    toggle.focus()
    await user.keyboard('{Enter}')
    expect(document.querySelector('.ribbon-field .lab-orb')).toHaveAttribute('data-animated', 'false')
    expect(toggle).toHaveAccessibleName('Resume ribbon animation')
    await user.keyboard(' ')
    expect(document.querySelector('.ribbon-field .lab-orb')).toHaveAttribute('data-animated', 'true')
  })

  it('welcomes the user and fills a suggested prompt without sending it', async () => {
    const { ask } = mockBackend()
    const user = userEvent.setup()
    launch()
    expect(screen.getByRole('heading', { name: 'What can we find today?' })).toBeVisible()
    expect(send()).toBeDisabled()
    expect(orbPhase()).toBe('idle')
    await user.type(input(), '   {Enter}')
    expect(ask).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Summarize key points' }))
    expect(input()).toHaveValue('Summarize the main points in my indexed documents.')
    expect(input()).toHaveFocus()
    expect(orbPhase()).toBe('focused')
    expect(ask).not.toHaveBeenCalled()
    await user.tab()
    expect(orbPhase()).toBe('idle')
  })

  it('directs the user to Documents when the index is empty', async () => {
    mockBackend({ 'GET /index/status': () => json(statusFor(0)) })
    launch()
    expect(await screen.findByText('Upload and index a PDF to ask questions about its contents.')).toBeVisible()
    expect(screen.getByRole('link', { name: 'Go to Documents' })).toHaveAttribute('href', '/documents')
    expect(screen.queryByRole('button', { name: 'Summarize key points' })).not.toBeInTheDocument()
  })

  it('fills every suggested prompt with a complete, self-contained question', async () => {
    mockBackend()
    const user = userEvent.setup()
    launch()
    const fullPrompts: Record<string, RegExp> = {
      'Summarize key points': /Summarize the main points in my indexed documents\.$/,
      'Find a detail': /details about a specific clause, date, or figure in my documents\.$/,
      'Compare documents': /Compare the key differences across my indexed documents\.$/,
      'Find action items': /What action items or next steps are mentioned in my documents\?$/,
    }
    for (const [label, pattern] of Object.entries(fullPrompts)) {
      await user.clear(input())
      await user.click(screen.getByRole('button', { name: label }))
      const value = (input() as HTMLTextAreaElement).value
      expect(value).toMatch(pattern)
      expect(value.trim().endsWith(' ')).toBe(false)
    }
  })

  it('handles Shift+Enter, IME, repeated Enter, loading, and a Strict Mode rerender with one request', async () => {
    const pending = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(pending.promise)
    const user = userEvent.setup()
    const view = launch()
    await user.type(input(), '  Qual é a regra?{Shift>}{Enter}{/Shift}Considere o código.  ')
    expect(input()).toHaveValue('  Qual é a regra?\nConsidere o código.  ')
    fireEvent.compositionStart(input())
    fireEvent.keyDown(input(), { key: 'Enter', isComposing: true })
    expect(ask).not.toHaveBeenCalled()
    fireEvent.compositionEnd(input())
    await user.keyboard('{Enter}')
    await user.keyboard('{Enter}{Enter}')
    expect(thread().getByLabelText('Your message').querySelector('.user-bubble')?.textContent).toBe('  Qual é a regra?\nConsidere o código.  ')
    expect(orbPhase()).toBe('processing')
    expect(thread().getByText('Aurora is thinking…')).toBeVisible()
    expect(input()).toHaveFocus()
    expect(screen.getByRole('button', { name: 'Stop generating' })).toBeEnabled()
    view.rerender(<StrictMode><App /></StrictMode>)
    expect(ask).toHaveBeenCalledTimes(1)
    expect(JSON.parse(String(ask.mock.calls[0][0]?.body))).toEqual({ question: '  Qual é a regra?\nConsidere o código.  ' })
    await act(async () => {
      pending.resolve(json(response()))
      // Synchronize with the real lazy renderer on a cold module load.
      await import('@/features/chat/components/MarkdownRenderer')
    })
    expect(await thread().findByText('Review it annually.')).toBeVisible()
    expect(orbPhase()).toBe('completed')
    expect(thread().queryByText('Aurora is thinking…')).not.toBeInTheDocument()
  })

  it('sends only once when Send is activated twice', async () => {
    const request = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(request.promise)
    launch()
    fireEvent.change(input(), { target: { value: 'Question' } })
    const button = send()
    fireEvent.click(button)
    fireEvent.click(button)
    expect(ask).toHaveBeenCalledTimes(1)
    await act(async () => request.resolve(json(response())))
  })

  it('stops a pending request and discards a late response', async () => {
    const pending = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(pending.promise)
    const user = userEvent.setup()
    launch()
    await user.type(input(), 'A question I want to abort')
    await user.click(send())
    const stop = screen.getByRole('button', { name: 'Stop generating' })
    const signal = ask.mock.calls[0][0]?.signal as AbortSignal
    expect(signal.aborted).toBe(false)
    await user.click(stop)
    expect(signal.aborted).toBe(true)
    expect(orbPhase()).toBe('stopped')
    expect(thread().queryByText('Aurora is thinking…')).not.toBeInTheDocument()
    expect(thread().getByText('Generation stopped.')).toBeVisible()
    // The original user question remains visible.
    expect(thread().getByLabelText('Your message').querySelector('.user-bubble')?.textContent).toBe('A question I want to abort')
    // A late server response must not overwrite the stopped state.
    await act(async () => pending.resolve(json(response('A question I want to abort', 'Late answer that must not appear'))))
    expect(screen.queryByText('Late answer that must not appear')).not.toBeInTheDocument()
    expect(thread().getByText('Generation stopped.')).toBeVisible()
  })

  it('can submit a new request after stopping and can retry the stopped one', async () => {
    const first = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(first.promise)
    const user = userEvent.setup()
    launch()
    await user.type(input(), 'First aborted question')
    await user.click(send())
    await user.click(screen.getByRole('button', { name: 'Stop generating' }))
    expect(await thread().findByText('Generation stopped.')).toBeVisible()
    // Retry the stopped message.
    const retry = deferred<Response>()
    ask.mockReturnValueOnce(retry.promise)
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(ask).toHaveBeenCalledTimes(2)
    expect(await thread().findByText('Aurora is thinking…')).toBeVisible()
    await act(async () => first.resolve(json(response('First aborted question', 'Stale result'))))
    await act(async () => retry.resolve(json(response('First aborted question', 'Retried answer'))))
    expect(await thread().findByText('Retried answer')).toBeVisible()
    expect(screen.queryByText('Stale result')).not.toBeInTheDocument()
    expect(thread().queryByText('Generation stopped.')).not.toBeInTheDocument()
  })

  it('lets the user read earlier messages while a response arrives, then jump to the latest', async () => {
    const pending = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(pending.promise)
    const user = userEvent.setup()
    launch()
    await enter('A long conversation')
    const viewport = screen.getByRole('log')
    Object.defineProperties(viewport, { scrollHeight: { value: 1000 }, clientHeight: { value: 300 } })
    viewport.scrollTop = 240
    fireEvent.scroll(viewport)
    await act(async () => pending.resolve(json(response('A long conversation', 'Latest answer'))))
    expect(viewport.scrollTop).toBe(240)
    await user.click(screen.getByRole('button', { name: 'Jump to latest' }))
    expect(viewport.scrollTop).toBe(1000)
    expect(viewport).toHaveFocus()
  })

  it('manually retries the original question and replaces its failed assistant entry', async () => {
    const { ask } = mockBackend()
    const retry = deferred<Response>()
    ask.mockResolvedValueOnce(json({ detail: 'internal diagnostic' }, 504)).mockReturnValueOnce(retry.promise)
    const user = userEvent.setup()
    launch()
    await enter('What is the retention policy?')
    expect(await screen.findByRole('alert')).toHaveTextContent('The AI model took too long to respond.')
    expect(orbPhase()).toBe('error')
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(thread().getByText('Aurora is thinking…')).toBeVisible()
    expect(thread().getAllByLabelText('Your message')).toHaveLength(1)
    expect(orbPhase()).toBe('processing')
    await act(async () => retry.resolve(json(response())))
    expect(await thread().findAllByText('Review it annually.')).toHaveLength(1)
    expect(orbPhase()).toBe('completed')
    expect(ask).toHaveBeenCalledTimes(2)
    expect(ask.mock.calls.map(([options]) => options?.body)).toEqual([
      '{"question":"What is the retention policy?"}', '{"question":"What is the retention policy?"}',
    ])
  })

  it('tracks the active attempt when retrying an older reply', async () => {
    const retry = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockResolvedValueOnce(json({}, 502)).mockResolvedValueOnce(json({}, 504)).mockReturnValueOnce(retry.promise)
    const user = userEvent.setup()
    launch()
    await enter('First request')
    await thread().findByText('The AI service encountered an error while generating the answer.')
    await enter('Second request')
    await thread().findByText('The AI model took too long to respond. Please try again.')
    expect(orbPhase()).toBe('error')
    await user.click(thread().getAllByRole('button', { name: 'Retry' })[0])
    expect(orbPhase()).toBe('processing')
    await act(async () => {
      retry.resolve(json(response('First request', 'Earlier reply recovered.')))
      await import('@/features/chat/components/MarkdownRenderer')
    })
    expect(await thread().findByText('Earlier reply recovered.')).toBeVisible()
    expect(orbPhase()).toBe('completed')
    expect(thread().getAllByLabelText('Your message')).toHaveLength(2)
    expect(ask).toHaveBeenCalledTimes(3)
  })

  it('isolates simultaneous chats and restores a draft across routes', async () => {
    const first = deferred<Response>()
    const second = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const user = userEvent.setup()
    launch()
    await enter('First question')
    await user.type(input(), 'A draft in the first chat')
    await user.click(screen.getByRole('button', { name: 'New chat' }))
    expect(screen.getByRole('heading', { name: 'What can we find today?' })).toBeVisible()
    expect(input()).toHaveValue('')
    await enter('Second question')
    await act(async () => first.resolve(json(response('First question', 'First result'))))
    expect(thread().queryByText('First result')).not.toBeInTheDocument()
    expect(thread().getByText('Aurora is thinking…')).toBeVisible()
    await act(async () => second.resolve(json(response('Second question', 'Second result'))))
    expect(await thread().findByText('Second result')).toBeVisible()
    await user.click(screen.getByRole('link', { name: 'Documents' }))
    expect(await screen.findByRole('heading', { name: 'Documents' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'First question' }))
    expect(thread().getByText('First result')).toBeVisible()
    expect(input()).toHaveValue('A draft in the first chat')
    expect(ask).toHaveBeenCalledTimes(2)
  })

  it('searches, renames, and deletes a conversation only after confirmation', async () => {
    mockBackend()
    const user = userEvent.setup()
    launch()
    await enter('An initial title')
    await thread().findByText('Review it annually.')
    await user.click(screen.getByRole('button', { name: 'Search conversations' }))
    const search = within(screen.getByRole('dialog', { name: 'Search conversations' }))
    await user.type(search.getByRole('searchbox'), 'initial')
    await user.click(search.getByRole('button', { name: 'An initial title' }))
    let options = screen.getByRole('button', { name: 'Options for An initial title' })
    await user.click(options)
    await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
    const rename = within(screen.getByRole('dialog', { name: 'Rename conversation' }))
    await user.clear(rename.getByRole('textbox'))
    await user.type(rename.getByRole('textbox'), 'Policy notes')
    await user.click(rename.getByRole('button', { name: 'Save title' }))
    options = screen.getByRole('button', { name: 'Options for Policy notes' })
    await waitFor(() => expect(options).toHaveFocus())
    await user.click(options)
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    const remove = within(screen.getByRole('alertdialog', { name: 'Delete conversation?' }))
    await user.click(remove.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Policy notes' })).toBeVisible()
    await user.click(options)
    await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
    await user.click(screen.getByRole('button', { name: 'Delete conversation' }))
    expect(screen.queryByRole('button', { name: 'Policy notes' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'What can we find today?' })).toBeVisible()
  })

  it('ignores a late response after its conversation is cleared', async () => {
    const pending = deferred<Response>()
    const { ask } = mockBackend()
    ask.mockReturnValueOnce(pending.promise)
    const user = userEvent.setup()
    launch()
    await enter('Delete my pending chat')
    const signal = ask.mock.calls[0][0]?.signal
    await user.click(screen.getByRole('link', { name: 'Settings' }))
    await user.click(await screen.findByRole('button', { name: 'Clear history' }))
    const dialog = within(screen.getByRole('alertdialog'))
    await user.click(dialog.getByRole('button', { name: 'Clear history' }))
    expect(signal?.aborted).toBe(true)
    await act(async () => pending.resolve(json(response('Delete my pending chat', 'Discard this answer'))))
    await user.click(screen.getByRole('link', { name: 'AI Chat' }))
    expect(screen.getByRole('heading', { name: 'What can we find today?' })).toBeVisible()
    expect(screen.queryByText('Discard this answer')).not.toBeInTheDocument()
  })
})

describe('assistant presentation', () => {
  it('renders Markdown, keeps unsafe HTML and links inert, and copies code', async () => {
    const { ask } = mockBackend()
    const user = userEvent.setup()
    const copy = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    ask.mockResolvedValueOnce(json(response('Explain', [
      '## Summary', '**Retention** is important.', '| Field | Value |\n| --- | --- |\n| Policy | Annual |',
      '```python\nprint("Olá")\n```', '<img src=x onerror="alert(1)">', '[Blocked](javascript:alert%281%29)',
      '[Allowed](https://example.com/)',
    ].join('\n\n'))))
    launch()
    await enter('Explain')
    expect(await thread().findByRole('heading', { name: 'Summary' })).toBeVisible()
    expect(thread().getByRole('table')).toBeVisible()
    expect(thread().getByText('Retention').tagName).toBe('STRONG')
    expect(thread().queryByRole('img')).not.toBeInTheDocument()
    expect(thread().queryByRole('link', { name: 'Blocked' })).not.toBeInTheDocument()
    expect(thread().getByRole('link', { name: 'Allowed' })).toHaveAttribute('rel', 'noopener noreferrer')
    await user.click(thread().getByRole('button', { name: 'Copy code' }))
    expect(copy).toHaveBeenCalledWith('print("Olá")')
    expect(thread().getAllByText('Copied').length).toBeGreaterThan(0)
  })

  it('links repeated Unicode references to the matching source and keeps duplicate filenames distinct', async () => {
    const { ask } = mockBackend()
    const user = userEvent.setup()
    const answer = 'Policy [doc:Guia de operações.pdf p:4] repeated [doc:Guia de operações.pdf p:4], ambiguous [doc:Guia de operações.pdf p:5] and unknown [doc:missing.pdf p:2].'
    ask.mockResolvedValueOnce(json({
      ...response('Sources', answer),
      citations: [
        source, { ...source, chunk_index: 9 }, { ...source, page: 5, chunk_index: 10 },
        { ...source, page: 5, document_id: 'second-id' }, { ...source, document_id: 'page-unknown', page: null },
      ],
    }))
    launch()
    await enter('Sources')
    const citations = await thread().findAllByRole('button', { name: 'Source 1: Guia de operações.pdf, page 4' })
    expect(citations).toHaveLength(2)
    expect(thread().queryByRole('button', { name: /page 5/ })).not.toBeInTheDocument()
    expect(thread().getByText(/doc:missing\.pdf/)).toBeVisible()
    await user.click(citations[0])
    expect(thread().getByRole('list')).toBeVisible()
    expect(thread().getAllByRole('listitem')).toHaveLength(4)
    expect(thread().getByText('second-id')).toBeVisible()
    expect(thread().getByText('page-unknown')).toBeVisible()
    expect(thread().getAllByText('Revise the retention policy annually.')[0].closest('li')).toHaveFocus()
  })

  it.each([
    ['no_relevant_context', /couldn’t find enough relevant information/],
    ['llm_not_configured', /currently unconfigured/],
    ['empty_model_response', /returned an empty response/],
    ['model_abstained', /sufficiently supported answer/],
    ['missing_valid_citations', /couldn’t verify the generated response/],
  ])('renders %s as an informational abstention', async (reason, text) => {
    const { ask } = mockBackend()
    ask.mockResolvedValueOnce(json(response('My question', null, reason)))
    launch()
    await enter('My question')
    expect(await thread().findByText(text)).toBeVisible()
    expect(thread().queryByRole('alert')).not.toBeInTheDocument()
    expect(thread().queryByText('Sources')).not.toBeInTheDocument()
  })

  it.each([
    [400, /couldn’t accept that question/],
    [422, /couldn’t accept that question/],
    [429, /temporarily busy.*Suggested wait: 17 seconds/],
    [502, /encountered an error while generating/],
    [503, /currently unavailable/],
    [504, /model took too long/],
  ])('shows a safe message for HTTP %s and does not retry automatically', async (status, text) => {
    const { ask } = mockBackend()
    ask.mockResolvedValueOnce(json({ detail: 'private internal details' }, status, { 'Retry-After': '17' }))
    launch()
    await enter('My question')
    expect(await thread().findByRole('alert')).toHaveTextContent(text)
    expect(screen.queryByText('private internal details')).not.toBeInTheDocument()
    expect(ask).toHaveBeenCalledTimes(1)
  })

  it('renders a recoverable connection failure', async () => {
    const { ask } = mockBackend()
    ask.mockRejectedValueOnce(new TypeError('fetch failed'))
    launch()
    await enter('My question')
    expect(await thread().findByRole('alert')).toHaveTextContent('Cannot connect to the Aurora backend.')
    expect(thread().getByRole('button', { name: 'Retry' })).toBeEnabled()
  })
})
