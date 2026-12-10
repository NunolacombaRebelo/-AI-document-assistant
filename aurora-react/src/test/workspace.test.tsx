import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'
import App from '@/App'
import { deferred, doc, json, mockBackend, source, statusFor } from './fixtures'

beforeEach(() => window.history.replaceState(null, '', '/'))

it('collapses desktop navigation while retaining workspace links and opens only the supported routes', async () => {
  mockBackend()
  const user = userEvent.setup()
  render(<App />)
  const sidebar = within(document.getElementById('desktop-sidebar')!)
  await user.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
  expect(screen.getByRole('button', { name: 'Expand sidebar' })).toHaveAttribute('aria-expanded', 'false')
  expect(sidebar.queryByRole('region', { name: 'Conversation history' })).not.toBeInTheDocument()
  expect(sidebar.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual(['/', '/documents', '/agents', '/settings'])
  await user.click(sidebar.getByRole('link', { name: 'AI Agents' }))
  expect(await screen.findByRole('heading', { name: 'Agents are planned' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Expand sidebar' }))
  expect(sidebar.getByRole('region', { name: 'Conversation history' })).toBeVisible()
})

it('opens the navigation drawer, traps navigation in it, and restores focus on Escape', async () => {
  mockBackend()
  const user = userEvent.setup()
  render(<App />)
  const trigger = screen.getByRole('button', { name: 'Open navigation' })
  await user.click(trigger)
  let drawer = screen.getByRole('dialog', { name: 'Navigation' })
  expect(within(drawer).getByRole('button', { name: 'Close navigation' })).toHaveFocus()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(trigger).toHaveFocus())
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  await user.click(trigger)
  drawer = screen.getByRole('dialog', { name: 'Navigation' })
  await user.click(within(drawer).getByRole('link', { name: 'Documents' }))
  expect(await screen.findByRole('heading', { name: 'Documents' })).toBeVisible()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

it('applies and persists the selected theme preference', async () => {
  mockBackend()
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('link', { name: 'Settings' }))
  expect(await screen.findByRole('radio', { name: 'System' })).toBeChecked()
  await user.click(screen.getByRole('radio', { name: 'Dark' }))
  expect(document.documentElement).toHaveClass('dark')
  expect(localStorage.getItem('aurora.theme')).toBe('dark')
  await user.click(screen.getByRole('radio', { name: 'Light' }))
  expect(document.documentElement).not.toHaveClass('dark')
  expect(localStorage.getItem('aurora.theme')).toBe('light')
})

it('lists document status and metadata from FastAPI', async () => {
  window.history.replaceState(null, '', '/documents')
  mockBackend({ 'GET /documents': () => json({ documents: [
    doc,
    { ...doc, id: 'bad', filename: 'Scan.pdf', status: 'error', page_count: null, error: 'No text could be extracted.' },
  ] }) })
  render(<App />)
  expect(await screen.findByRole('heading', { name: doc.filename })).toBeVisible()
  expect(screen.getByText(/Text extracted · 5 pages/)).toBeVisible()
  expect(screen.getByText(/Extraction failed/)).toBeVisible()
  expect(screen.getByText('No text could be extracted.')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Index Scan.pdf' })).not.toBeInTheDocument()
})

it('shows an empty document library', async () => {
  window.history.replaceState(null, '', '/documents')
  mockBackend({ 'GET /documents': () => json({ documents: [] }) })
  render(<App />)
  expect(await screen.findByText('No documents yet')).toBeVisible()
})

it('posts a multipart PDF and shows a rejected upload without leaking details', async () => {
  window.history.replaceState(null, '', '/documents')
  const upload = vi.fn(() => json({ detail: 'private internal details' }, 400))
  const { fetch } = mockBackend({ 'POST /documents': upload })
  const user = userEvent.setup()
  render(<App />)
  const file = new File(['%PDF'], 'Example.pdf', { type: 'application/pdf' })
  await user.upload(await screen.findByLabelText('Upload a PDF'), file)
  await user.click(screen.getByRole('button', { name: 'Upload PDF' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('The upload was rejected.')
  expect(screen.queryByText('private internal details')).not.toBeInTheDocument()
  const uploadCall = fetch.mock.calls.find(([path, options]) => path === '/api/documents' && options?.method === 'POST')
  expect((uploadCall?.[1]?.body as FormData).get('file')).toEqual(file)
  expect(upload).toHaveBeenCalledTimes(1)
})

it('refreshes the library after a successful upload', async () => {
  window.history.replaceState(null, '', '/documents')
  let documents: typeof doc[] = []
  mockBackend({
    'GET /documents': () => json({ documents }),
    'POST /documents': () => {
      documents = [doc]
      return json(doc, 201)
    },
  })
  const user = userEvent.setup()
  render(<App />)
  const picker = await screen.findByLabelText('Upload a PDF')
  await user.upload(picker, new File(['%PDF'], doc.filename, { type: 'application/pdf' }))
  await user.click(screen.getByRole('button', { name: 'Upload PDF' }))
  expect(await screen.findByText('PDF uploaded. It’s ready to index.')).toBeVisible()
  expect(picker).toHaveValue('')
  expect(screen.getByRole('heading', { name: doc.filename })).toBeVisible()
})

it('shows real indexing results and refreshes the aggregate index count', async () => {
  window.history.replaceState(null, '', '/documents')
  const indexing = deferred<Response>()
  let count = 0
  const index = vi.fn(() => indexing.promise)
  mockBackend({ [`POST /documents/${doc.id}/index`]: index, 'GET /index/status': () => json(statusFor(count)) })
  const user = userEvent.setup()
  render(<App />)
  const button = await screen.findByRole('button', { name: `Index ${doc.filename}` })
  await user.click(button)
  expect(await screen.findByText('Indexing…')).toBeVisible()
  expect(button).toBeDisabled()
  count = 1
  indexing.resolve(json({ document_id: doc.id, chunks_indexed: 3, vectors_added: 0 }))
  expect(await screen.findByText('3 passages indexed · 0 vectors added')).toBeVisible()
  expect(screen.getByRole('link', { name: '1 indexed document' })).toBeVisible()
  expect(button).toHaveTextContent('Reindex')
  expect(index).toHaveBeenCalledTimes(1)
})

it('shows when FastAPI refuses to index a document', async () => {
  window.history.replaceState(null, '', '/documents')
  mockBackend({ [`POST /documents/${doc.id}/index`]: () => json({}, 409) })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: `Index ${doc.filename}` }))
  expect(await screen.findByRole('alert')).toHaveTextContent('This document has no extractable text to index.')
})

it('searches for passages and renders the page and matching text', async () => {
  window.history.replaceState(null, '', '/documents')
  const { fetch } = mockBackend({ 'POST /search': () => json({
    query: 'retention', mode: 'lexical', citations: [source],
    results: [{ ...source, chunk_id: 'match-one', text: 'Revise the retention policy annually.', score: 2.5, sources: ['lexical'] }],
  }) })
  const user = userEvent.setup()
  render(<App />)
  await user.type(await screen.findByRole('searchbox', { name: 'Search indexed documents' }), 'retention{Enter}')
  expect(await screen.findByText('Revise the retention policy annually.')).toBeVisible()
  expect(screen.getByText('Page 4')).toBeVisible()
  expect(fetch).toHaveBeenCalledWith('/api/search', expect.objectContaining({ body: '{"query":"retention"}' }))
})
