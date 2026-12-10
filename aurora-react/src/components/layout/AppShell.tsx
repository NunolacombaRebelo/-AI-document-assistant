import { useEffect, useState } from 'react'
import { CloudOff, Database, Menu, PanelLeft, X } from 'lucide-react'
import { Dialog } from 'radix-ui'
import { Link, Outlet, useLocation } from 'react-router'
import { useBackendStatus } from '@/app/use-backend-status'
import { Button } from '@/components/ui/button'
import { useChat } from '@/features/chat/state/use-chat'
import { useIndexStatus } from '@/features/documents/queries'
import { Sidebar } from './Sidebar'

const pageNames: Record<string, string> = { '/': 'AI Chat', '/documents': 'Documents', '/agents': 'AI Agents', '/settings': 'Settings' }

export function AppShell() {
  const [collapsed, setCollapsed] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const { pathname } = useLocation()
  const { activeId, conversations } = useChat()
  const index = useIndexStatus()
  const backend = useBackendStatus()
  const page = pageNames[pathname] ?? 'Workspace'
  const chatRoute = pathname === '/'
  const title = chatRoute ? conversations.find((item) => item.id === activeId)?.title : null
  const indexed = index.data?.documents_indexed

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 768px)')
    function closeOnDesktop(event: MediaQueryListEvent) {
      if (event.matches) setDrawer(false)
    }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])

  return <div className="app-shell" data-aurora-workspace="true">
    <a className="skip-link" href="#workspace-main">Skip to content</a>
    <aside id="desktop-sidebar" className={collapsed ? 'desktop-sidebar sidebar-collapsed' : 'desktop-sidebar'}><Sidebar collapsed={collapsed} auroraIdentity /></aside>
    <div className="workspace">
      {backend === 'offline' && <div className="offline-banner" role="status">
        <CloudOff size={15} aria-hidden="true" />
        <span>Aurora backend is offline. Uploads, indexing and AI answers are unavailable until it reconnects.</span>
      </div>}
      <header className="topbar">
        <Button className="desktop-toggle" size="icon" variant="ghost" aria-expanded={!collapsed}
          aria-controls="desktop-sidebar" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          onClick={() => setCollapsed(!collapsed)}><PanelLeft size={19} /></Button>
        <Dialog.Root open={drawer} onOpenChange={setDrawer}>
          <Dialog.Trigger asChild><Button className="mobile-trigger" variant="ghost" size="icon" aria-label="Open navigation"><Menu size={21} /></Button></Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="overlay drawer-overlay" />
            <Dialog.Content className="drawer" data-aurora-workspace="true">
              <Dialog.Title className="sr-only">Navigation</Dialog.Title>
              <Dialog.Description className="sr-only">Workspace pages and conversations.</Dialog.Description>
              <Sidebar auroraIdentity onNavigate={() => setDrawer(false)} closeControl={
                <Dialog.Close asChild><Button className="drawer-close" variant="ghost" size="icon" aria-label="Close navigation"><X size={20} /></Button></Dialog.Close>
              } />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
        <div className="topbar-title"><span>{page}</span>{title && <><span className="breadcrumb-separator" aria-hidden="true">/</span><span className="active-title" title={title}>{title}</span></>}</div>
        <Link className="index-indicator" to="/documents">
          <Database size={14} />
          <span>{indexed === undefined ? (index.isError ? 'Index unavailable' : 'Checking index…') : `${indexed} indexed ${indexed === 1 ? 'document' : 'documents'}`}</span>
        </Link>
      </header>
      <main className="workspace-main" id="workspace-main" tabIndex={-1}><Outlet /></main>
    </div>
  </div>
}
