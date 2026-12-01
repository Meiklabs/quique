import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { cx } from '../lib/cx'

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger'
export type ButtonSize = 'sm' | 'md'

const BASE =
  'inline-flex items-center justify-center gap-1.5 rounded-lg font-medium whitespace-nowrap ' +
  'transition-colors duration-[var(--dur-micro)] ease-[var(--ease-out)] ' +
  'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ' +
  'disabled:pointer-events-none disabled:opacity-45'

const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-primary text-primary-ink hover:bg-primary-hover',
  secondary: 'bg-control text-ink hover:bg-control-hover active:bg-control-pressed',
  ghost: 'bg-transparent text-muted hover:bg-control hover:text-ink',
  danger: 'bg-danger text-danger-ink hover:brightness-95',
}

const SIZES: Record<ButtonSize, string> = {
  sm: 'h-[26px] px-2.5 text-[12px]',
  md: 'h-[var(--button-height)] px-3 text-[12.5px]',
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  children?: ReactNode
}

export function Button({ variant = 'secondary', size = 'md', className, type = 'button', ...props }: ButtonProps) {
  return <button type={type} className={cx(BASE, VARIANTS[variant], SIZES[size], className)} {...props} />
}

export interface IconButtonProps extends Omit<ButtonProps, 'children'> {
  label: string
  children: ReactNode
}

/** A square 26 px button that carries only a glyph; the label is for assistive tech. */
export function IconButton({ label, size = 'sm', className, children, ...props }: IconButtonProps) {
  return (
    <Button
      variant="ghost"
      size={size}
      aria-label={label}
      title={label}
      className={cx('w-[26px] px-0', className)}
      {...props}
    >
      {children}
    </Button>
  )
}
