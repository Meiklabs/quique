import type { ReactNode } from 'react'
import { cx } from '../lib/cx'

export interface CardProps {
  title?: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  className?: string
  bodyClassName?: string
  children?: ReactNode
}

export function Card({ title, subtitle, actions, className, bodyClassName, children }: CardProps) {
  return (
    <section className={cx('rounded-xl border border-line bg-card', className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5">
          <div className="min-w-0">
            {title && <h2 className="truncate text-[13px] font-semibold text-heading">{title}</h2>}
            {subtitle && <p className="truncate text-[12px] text-muted">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
        </header>
      )}
      <div className={cx('p-4', bodyClassName)}>{children}</div>
    </section>
  )
}

export interface EmptyStateProps {
  title: string
  description?: string
  icon?: ReactNode
  action?: ReactNode
  className?: string
}

export function EmptyState({ title, description, icon, action, className }: EmptyStateProps) {
  return (
    <div className={cx('flex flex-col items-center justify-center gap-2 px-6 py-10 text-center', className)}>
      {icon && <div className="text-muted [&>svg]:size-7">{icon}</div>}
      <p className="text-[13px] font-medium text-heading">{title}</p>
      {description && <p className="max-w-[46ch] text-[12px] text-muted">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export interface SkeletonProps {
  className?: string
  /** Screen readers announce the loading state via the containing region. */
  lines?: number
}

export function Skeleton({ className, lines = 1 }: SkeletonProps) {
  return (
    <div className="space-y-2" aria-hidden="true">
      {Array.from({ length: lines }, (_value, index) => (
        <div key={index} className={cx('skeleton h-3 rounded', className)} />
      ))}
    </div>
  )
}

/** A row of text with a label column, used all over the settings and detail views. */
export function DescriptionRow({
  label,
  children,
  mono = false,
}: {
  label: string
  children: ReactNode
  mono?: boolean
}) {
  return (
    <div className="flex gap-4 py-1 text-[12px]">
      <span className="w-40 shrink-0 text-muted">{label}</span>
      <span className={cx('min-w-0 break-words text-written', mono && 'font-mono text-[11.5px]')}>{children}</span>
    </div>
  )
}
