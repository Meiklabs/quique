import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Button, IconButton } from './Button'
import { IconClose } from './Icons'

export interface DialogProps {
  open: boolean
  onClose: () => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
  /** Width in px; the dialog caps itself against the viewport too. */
  width?: number
}

/**
 * A modal built on the native <dialog>, which brings the focus trap, Escape and
 * the top layer for free. Escape and a backdrop click both call `onClose`.
 */
export function Dialog({ open, onClose, title, description, children, footer, width = 480 }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const descriptionId = useId()

  useEffect(() => {
    const element = dialog.current
    if (!element) return
    if (open && !element.open) element.showModal()
    if (!open && element.open) element.close()
  }, [open])

  return (
    <dialog
      ref={dialog}
      className="app-dialog w-full"
      style={{ width }}
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        // The backdrop is the dialog box itself; the content stops propagation.
        if (event.target === dialog.current) onClose()
      }}
    >
      <div onClick={(event) => event.stopPropagation()}>
        <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 id={titleId} className="text-[13.5px] font-semibold text-heading">
              {title}
            </h2>
            {description && (
              <p id={descriptionId} className="mt-0.5 text-[12px] text-muted">
                {description}
              </p>
            )}
          </div>
          <IconButton label="Cerrar" onClick={onClose}>
            <IconClose size={14} />
          </IconButton>
        </header>
        {children && <div className="max-h-[60vh] overflow-auto px-4 py-3">{children}</div>}
        {footer && (
          <footer className="flex items-center justify-end gap-2 border-t border-line px-4 py-2.5">{footer}</footer>
        )}
      </div>
    </dialog>
  )
}

export interface ConfirmDialogProps {
  open: boolean
  title: string
  description?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = 'Continuar',
  cancelLabel = 'Cancelar',
  danger = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  return (
    <Dialog
      open={open}
      onClose={onCancel}
      title={title}
      description={description}
      width={420}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel}>
            {cancelLabel}
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    />
  )
}
