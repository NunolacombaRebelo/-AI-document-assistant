import { lazy, Suspense, useState } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router'
import { ThemeProvider } from '@/app/theme-provider'
import { AppShell } from '@/components/layout/AppShell'
import { ErrorBoundary } from '@/components/shared/ErrorBoundary'
import { ChatPage } from '@/features/chat/components/ChatPage'
import { ChatProvider } from '@/features/chat/state/chat-provider'

const DocumentsPage = lazy(() => import('@/features/documents/DocumentsPage').then((module) => ({ default: module.DocumentsPage })))
const AgentsPage = lazy(() => import('@/features/agents/AgentsPage').then((module) => ({ default: module.AgentsPage })))
const SettingsPage = lazy(() => import('@/features/settings/SettingsPage').then((module) => ({ default: module.SettingsPage })))

const DesignLabPage = import.meta.env.DEV
  ? lazy(() => import('@/features/design-lab/DesignLab').then((module) => ({ default: module.DesignLab })))
  : null


function App() {
  const [queryClient] = useState(() => new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  }))

  return <ThemeProvider><QueryClientProvider client={queryClient}><ChatProvider><BrowserRouter>
    <ErrorBoundary>
      <Suspense fallback={<div className="route-loading" role="status">Loading workspace…</div>}>
        <Routes>
          {DesignLabPage && <Route path="design-lab" element={<ErrorBoundary label="Design lab"><DesignLabPage /></ErrorBoundary>} />}
          <Route element={<AppShell />}>
            <Route index element={<ChatPage />} />
            <Route path="documents" element={<ErrorBoundary label="Documents"><DocumentsPage /></ErrorBoundary>} />
            <Route path="agents" element={<ErrorBoundary label="AI Agents"><AgentsPage /></ErrorBoundary>} />
            <Route path="settings" element={<ErrorBoundary label="Settings"><SettingsPage /></ErrorBoundary>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </Suspense>
    </ErrorBoundary>
  </BrowserRouter></ChatProvider></QueryClientProvider></ThemeProvider>
}

export default App
