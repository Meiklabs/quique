import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react'
import { cx } from '../lib/cx'
import { IconChevronDown } from './Icons'

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'children'> {
  label: string
  options: SelectOption[]
  /** Hide the label visually but keep it for assistive tech. */
  hideLabel?: boolean
  hint?: ReactNode
}

/**
 * A native <select>: it keeps the platform's keyboard behaviour and popup, and
 * only the closed control is restyled.
 */
export function Select({ label, options, hideLabel = false, hint, className, id, ...props }: SelectProps) {
  const generated = useId()
  const selectId = id ?? generated
  const hintId = hint ? `${selectId}-hint` : undefined

  return (
    <div className={cx('min-w-0', className)}>
      <label
        htmlFor={selectId}
        className={cx('mb-1 block text-[11px] font-medium uppercase tracking-wide text-muted', hideLabel && 'sr-only')}
      >
        {label}
      </label>
      <div className="relative">
        <select
          id={selectId}
          aria-describedby={hintId}
          className="h-[30px] w-full appearance-none rounded-lg border border-line bg-float pl-2.5 pr-7 text-[12.5px] text-ink focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-45"
          {...props}
        >
          {options.map((option) => (
            <option key={option.value} value={option.value} disabled={option.disabled}>
              {option.label}
            </option>
          ))}
        </select>
        <IconChevronDown
          size={14}
          className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-muted"
        />
      </div>
      {hint && (
        <p id={hintId} className="mt-1 text-[11.5px] text-muted">
          {hint}
        </p>
      )}
    </div>
  )
}

export interface TextInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange'> {
  label: string
  value: string
  onChange: (value: string) => void
  hint?: ReactNode
  /** Hide the label visually but keep it for assistive tech. */
  hideLabel?: boolean
}

/** A labelled single-line field; the value is the string, not the event. */
export function TextInput({
  label,
  value,
  onChange,
  hint,
  hideLabel = false,
  className,
  id,
  ...props
}: TextInputProps) {
  const generated = useId()
  const inputId = id ?? generated
  const hintId = hint ? `${inputId}-hint` : undefined

  return (
    <div className={cx('min-w-0', className)}>
      <label
        htmlFor={inputId}
        className={cx('mb-1 block text-[11px] font-medium uppercase tracking-wide text-muted', hideLabel && 'sr-only')}
      >
        {label}
      </label>
      <input
        id={inputId}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-describedby={hintId}
        className="h-[30px] w-full rounded-lg border border-line bg-float px-2.5 text-[12.5px] text-ink placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-45"
        {...props}
      />
      {hint && (
        <p id={hintId} className="mt-1 text-[11.5px] text-muted">
          {hint}
        </p>
      )}
    </div>
  )
}

export interface SwitchProps {
  checked: boolean
  onChange: (checked: boolean) => void
  label: string
  description?: ReactNode
  disabled?: boolean
}

export function Switch({ checked, onChange, label, description, disabled = false }: SwitchProps) {
  return (
    <label
      className={cx(
        'flex items-start gap-2.5 py-1',
        disabled ? 'opacity-45' : 'cursor-pointer',
      )}
    >
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cx(
          'relative mt-0.5 h-[18px] w-[30px] shrink-0 rounded-full border transition-colors duration-[var(--dur-base)]',
          'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
          checked ? 'border-primary bg-primary' : 'border-line bg-control',
        )}
      >
        <span
          aria-hidden="true"
          className={cx(
            'absolute top-[2px] size-[12px] rounded-full bg-white shadow-[var(--shadow-soft)] transition-[left] duration-[var(--dur-base)] ease-[var(--ease-out)]',
            checked ? 'left-[15px]' : 'left-[2px]',
          )}
        />
      </button>
      <span className="min-w-0">
        <span className="block text-[12.5px] text-ink">{label}</span>
        {description && <span className="mt-0.5 block text-[11.5px] text-muted">{description}</span>}
      </span>
    </label>
  )
}
