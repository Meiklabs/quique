import { useEffect, type ReactNode } from 'react'
import { cx } from '../lib/cx'
import { IconButton } from './Button'
import { IconChevronLeft, IconChevronRight, IconSearch, IconSidebar } from './Icons'

export interface NavItem {
  id: string
  label: string
  icon: ReactNode
  badge?: ReactNode
}

export interface SidebarProps {
  items: NavItem[]
  active: string
  onSelect: (id: string) => void
  onSearch?: () => void
  footer?: ReactNode
  collapsed: boolean
}

const SIDEBAR_WIDTH = 240

/**
 * The workspace rail: brand on top, search, the sections, and whatever the app
 * wants pinned at the bottom. It animates to zero width instead of unmounting,
 * so the content does not jump when it is toggled.
 */
export function Sidebar({ items, active, onSelect, onSearch, footer, collapsed }: SidebarProps) {
  return (
    <aside
      id="workspace-sidebar"
      aria-label="Navegación principal"
      style={{ width: collapsed ? 0 : SIDEBAR_WIDTH }}
      className={cx(
        'flex shrink-0 flex-col overflow-hidden border-r border-line bg-chrome',
        'transition-[width] duration-[var(--dur-surface)] ease-[var(--ease-out)]',
      )}
      aria-hidden={collapsed}
      inert={collapsed || undefined}
    >
      <div className="drag flex h-[var(--titlebar-height)] shrink-0 items-center gap-2.5 px-4">
        <img src="./favicon.png" alt="" className="size-6 rounded-[6px]" />
        <span className="text-[13px] font-semibold text-heading">Quique</span>
      </div>

      <div className="px-3 pb-2">
        <button
          type="button"
          onClick={onSearch}
          disabled={!onSearch}
          className="no-drag flex h-[30px] w-full items-center gap-2 rounded-lg px-2 text-[12.5px] text-muted hover:bg-control hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50"
        >
          <IconSearch />
          <span className="flex-1 text-left">Buscar</span>
          <kbd className="rounded border border-line px-1 text-[10.5px] text-muted">Ctrl K</kbd>
        </button>
      </div>

      <nav aria-label="Secciones" className="min-h-0 flex-1 overflow-y-auto px-2">
        <ul className="space-y-0.5">
          {items.map((item) => {
            const selected = item.id === active
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => onSelect(item.id)}
                  aria-current={selected ? 'page' : undefined}
                  className={cx(
                    'no-drag flex h-[30px] w-full items-center gap-2.5 rounded-lg px-2 text-[12.5px]',
                    'focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent',
                    selected ? 'bg-accent-soft font-medium text-accent' : 'text-written hover:bg-control hover:text-ink',
                  )}
                >
                  <span className={cx('shrink-0', selected ? 'text-accent' : 'text-muted')}>{item.icon}</span>
                  <span className="min-w-0 flex-1 truncate text-left">{item.label}</span>
                  {item.badge != null && <span className="shrink-0 text-[11px] text-muted">{item.badge}</span>}
                </button>
              </li>
            )
          })}
        </ul>
      </nav>

      {footer && <div className="border-t border-line px-3 py-2 text-[11.5px] text-muted">{footer}</div>}
    </aside>
  )
}

export interface ToolbarProps {
  title: ReactNode
  subtitle?: ReactNode
  onToggleSidebar: () => void
  sidebarCollapsed: boolean
  onBack?: () => void
  onForward?: () => void
  canBack?: boolean
  canForward?: boolean
  status?: ReactNode
  actions?: ReactNode
  /** Space kept clear for the Windows/Linux window controls. */
  reserveForWindowControls: boolean
}

export function Toolbar({
  title,
  subtitle,
  onToggleSidebar,
  sidebarCollapsed,
  onBack,
  onForward,
  canBack = false,
  canForward = false,
  status,
  actions,
  reserveForWindowControls,
}: ToolbarProps) {
  return (
    <header
      className="drag flex h-[var(--titlebar-height)] shrink-0 items-center gap-2 border-b border-line bg-bg px-3"
      style={{ paddingRight: reserveForWindowControls ? 150 : 12 }}
    >
      <IconButton
        label={sidebarCollapsed ? 'Mostrar barra lateral' : 'Ocultar barra lateral'}
        onClick={onToggleSidebar}
        aria-expanded={!sidebarCollapsed}
        aria-controls="workspace-sidebar"
        aria-keyshortcuts="Control+Shift+S"
        className="no-drag"
      >
        <IconSidebar />
      </IconButton>

      {(onBack || onForward) && (
        <span className="no-drag flex items-center">
          <IconButton label="Atrás" onClick={onBack} disabled={!canBack}>
            <IconChevronLeft size={14} />
          </IconButton>
          <IconButton label="Adelante" onClick={onForward} disabled={!canForward}>
            <IconChevronRight size={14} />
          </IconButton>
        </span>
      )}

      <div className="min-w-0 flex-1">
        <h1 className="truncate text-[13px] font-semibold text-heading">{title}</h1>
        {subtitle && <p className="truncate text-[11.5px] text-muted">{subtitle}</p>}
      </div>

      {status && <div className="no-drag shrink-0">{status}</div>}
      {actions && <div className="no-drag flex shrink-0 items-center gap-1.5">{actions}</div>}
    </header>
  )
}

export interface ShellProps {
  items: NavItem[]
  active: string
  onSelect: (id: string) => void
  title: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  status?: ReactNode
  sidebarFooter?: ReactNode
  collapsed: boolean
  onToggleSidebar: () => void
  onSearch?: () => void
  children: ReactNode
}

/** Sidebar plus toolbar plus a scrollable content area, with the window chrome. */
export function Shell({
  items,
  active,
  onSelect,
  title,
  subtitle,
  actions,
  status,
  sidebarFooter,
  collapsed,
  onToggleSidebar,
  onSearch,
  children,
}: ShellProps) {
  return (
    <div className="flex h-full bg-bg text-ink">
      <Sidebar
        items={items}
        active={active}
        onSelect={onSelect}
        onSearch={onSearch}
        footer={sidebarFooter}
        collapsed={collapsed}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <Toolbar
          title={title}
          subtitle={subtitle}
          onToggleSidebar={onToggleSidebar}
          sidebarCollapsed={collapsed}
          status={status}
          actions={actions}
          reserveForWindowControls={window.meik.platform !== 'darwin'}
        />
        <main className="min-h-0 flex-1 overflow-auto">{children}</main>
      </div>
    </div>
  )
}

/**
 * The workspace shortcuts: Ctrl+Shift+S toggles the rail, Ctrl+K opens the
 * search palette, Ctrl+F jumps to the library filter and Ctrl+, opens Settings
 * (⌘ on a Mac). Typing in a field keeps Ctrl+F for the field itself.
 */
export function useWorkspaceShortcuts({
  onToggleSidebar,
  onSearch,
  onFocusFilter,
  onOpenSettings,
}: {
  onToggleSidebar: () => void
  onSearch?: () => void
  onFocusFilter?: () => void
  onOpenSettings?: () => void
}): void {
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.isComposing) return
      const command = window.meik.platform === 'darwin' ? event.metaKey : event.ctrlKey
      if (!command) return

      if (event.shiftKey && event.code === 'KeyS') {
        event.preventDefault()
        if (!event.repeat) onToggleSidebar()
        return
      }
      if (!event.shiftKey && event.code === 'KeyK' && onSearch) {
        event.preventDefault()
        if (!event.repeat) onSearch()
        return
      }
      const typing = event.target instanceof HTMLElement && isTextField(event.target)
      if (!event.shiftKey && event.code === 'KeyF' && onFocusFilter && !typing) {
        event.preventDefault()
        if (!event.repeat) onFocusFilter()
        return
      }
      if (!event.shiftKey && event.code === 'Comma' && onOpenSettings) {
        event.preventDefault()
        if (!event.repeat) onOpenSettings()
      }
    }

    window.addEventListener('keydown', handler, true)
    return () => window.removeEventListener('keydown', handler, true)
  }, [onToggleSidebar, onSearch, onFocusFilter, onOpenSettings])
}

function isTextField(element: HTMLElement): boolean {
  if (element.isContentEditable) return true
  if (element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement) return true
  if (!(element instanceof HTMLInputElement)) return false
  return !['button', 'checkbox', 'radio', 'range', 'submit'].includes(element.type)
}
