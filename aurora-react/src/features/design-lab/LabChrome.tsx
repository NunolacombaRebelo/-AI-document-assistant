import { useEffect, useState, type ReactNode } from 'react'
import {
  ArrowLeft, ArrowUpRight, Bot, FileText, FlaskConical, Menu, MessageSquare,
  Moon, PanelLeftClose, PanelLeftOpen, Plus, Settings, Sun, X,
} from 'lucide-react'
import { Dialog } from 'radix-ui'
import { Link } from 'react-router'
import { AuroraGlyph } from '@/components/aurora/AuroraOrb'

export type LabTheme = 'dark' | 'light'

const routes = [
  { label: 'AI Chat', to: '/design-lab', Icon: MessageSquare },
  { label: 'Documents', to: '/documents', Icon: FileText },
  { label: 'AI Agents', to: '/agents', Icon: Bot },
  { label: 'Settings', to: '/settings', Icon: Settings },
]

function LabSidebar({ collapsed = false, onReset, onNavigate, closeControl }: {
  collapsed?: boolean
  onReset: () => void
  onNavigate?: () => void
  closeControl?: ReactNode
}) {
  return <div className="lab-sidebar-inner">
    <div className="lab-sidebar-top">
      <div className="lab-wordmark">
        <span className="lab-brand-icon" aria-hidden="true"><AuroraGlyph size={24} /></span>
        <span className="lab-sidebar-text">Aurora</span>
      </div>
      {closeControl}
    </div>
    <button type="button" className="lab-new-chat" onClick={onReset} title="New preview chat" aria-label="New preview chat">
      <Plus size={17} /><span className="lab-sidebar-text">New chat</span>
    </button>
    <nav aria-label={collapsed ? 'Compact workspace' : 'Workspace'} className="lab-nav">
      <span className="lab-sidebar-text lab-nav-label">Workspace</span>
      {routes.map(({ label, to, Icon }) => <Link key={to} to={to}
        aria-current={to === '/design-lab' ? 'page' : undefined}
        aria-label={label} title={label} onClick={onNavigate}>
        <Icon size={18} strokeWidth={1.65} /><span className="lab-sidebar-text">{label}</span>
        {to !== '/design-lab' && <ArrowUpRight size={13} className="lab-nav-return" aria-hidden="true" />}
      </Link>)}
    </nav>
    <Link className="lab-sidebar-exit" to="/" aria-label="Exit design lab" title="Exit design lab" onClick={onNavigate}>
      <ArrowLeft size={17} /><span className="lab-sidebar-text">Exit design lab</span>
    </Link>
  </div>
}

export function LabChrome({ theme, onTheme, onReset, animate, children }: {
  theme: LabTheme
  onTheme: (theme: LabTheme) => void
  onReset: () => void
  animate: boolean
  children: ReactNode
}) {
  const [collapsed, setCollapsed] = useState(false)
  const [drawer, setDrawer] = useState(false)

  useEffect(() => {
    if (!drawer) return
    const desktop = window.matchMedia('(min-width: 768px)')
    function onDesktop(event: MediaQueryListEvent) {
      if (event.matches) setDrawer(false)
    }
    desktop.addEventListener('change', onDesktop)
    return () => desktop.removeEventListener('change', onDesktop)
  }, [drawer])

  function reset() {
    setDrawer(false)
    onReset()
  }

  return <div className="design-lab" data-lab-theme={theme} data-lab-motion={animate} data-collapsed={collapsed}>
    <a href="#lab-main" className="lab-skip">Skip to preview</a>
    <aside className="lab-sidebar" id="lab-sidebar">
      <LabSidebar collapsed={collapsed} onReset={reset} />
    </aside>
    <div className="lab-workspace">
      <header className="lab-top">
        <div className="lab-breadcrumb">
          <button type="button" className="lab-icon-button lab-collapse" onClick={() => setCollapsed(!collapsed)}
            aria-controls="lab-sidebar" aria-expanded={!collapsed}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <Dialog.Root open={drawer} onOpenChange={setDrawer}>
            <Dialog.Trigger asChild>
              <button type="button" aria-label="Open navigation" className="lab-icon-button lab-mobile-trigger"><Menu size={20} /></button>
            </Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className="lab-drawer-overlay" />
              <Dialog.Content className="lab-portal lab-drawer" data-lab-theme={theme} data-lab-motion={animate}>
                <Dialog.Title className="sr-only">Workspace navigation</Dialog.Title>
                <Dialog.Description className="sr-only">Navigate within Aurora or exit the design lab.</Dialog.Description>
                <LabSidebar onReset={reset} onNavigate={() => setDrawer(false)}
                  closeControl={<Dialog.Close asChild><button className="lab-icon-button" type="button" aria-label="Close navigation"><X size={19} /></button></Dialog.Close>} />
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
          <span className="lab-crumb-parent">Workspace</span>
          <span className="lab-crumb-divider" aria-hidden="true">/</span>
          <span className="lab-crumb-current">AI Chat</span>
        </div>
        <div className="lab-top-right">
          <a href="#lab-controls" className="lab-preview-link"><FlaskConical size={14} /><span>Design lab</span></a>
          <div className="lab-theme-switch" role="group" aria-label="Preview theme">
            <span className="lab-theme-indicator" aria-hidden="true" />
            <button type="button" className="lab-icon-button" aria-pressed={theme === 'light'} aria-label="Light theme" title="Light theme" onClick={() => onTheme('light')}><Sun size={16} /></button>
            <button type="button" className="lab-icon-button" aria-pressed={theme === 'dark'} aria-label="Dark theme" title="Dark theme" onClick={() => onTheme('dark')}><Moon size={15} /></button>
          </div>
        </div>
      </header>
      <main id="lab-main" className="lab-main" tabIndex={-1}>{children}</main>
    </div>
  </div>
}
