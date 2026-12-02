import { useEffect, useId, useRef } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Button } from './Button'

export interface ConfirmDialogProps {
  open: boolean
  title: string
  description: string
  confirmLabel?: string
  cancelLabel?: string
  /**
   * Optional element to restore focus to when the dialog closes. Useful when
   * the control that opened the dialog (such as a popup menu item) unmounts
   * before the dialog closes.
   */
  returnFocusTo?: HTMLElement | null
  onConfirm: () => void
  onCancel: () => void
}

/**
 * Non-blocking, accessible in-app confirmation dialog styled to match the
 * application's stationery surfaces. Replaces `window.confirm` so prompts stay
 * testable and visually consistent.
 */
export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  returnFocusTo = null,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId()
  const descriptionId = useId()
  const cancelButtonRef = useRef<HTMLButtonElement | null>(null)
  const confirmButtonRef = useRef<HTMLButtonElement | null>(null)
  const onCancelRef = useRef(onCancel)
  const returnFocusTargetRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    onCancelRef.current = onCancel
  }, [onCancel])

  useEffect(() => {
    if (open) {
      returnFocusTargetRef.current = returnFocusTo
    }
  }, [open, returnFocusTo])

  useEffect(() => {
    if (!open) {
      return
    }
    const previousFocus =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
    cancelButtonRef.current?.focus()

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onCancelRef.current()
        return
      }

      if (event.key === 'Tab') {
        const focusable = [
          cancelButtonRef.current,
          confirmButtonRef.current,
        ].filter((el): el is HTMLButtonElement => el !== null && !el.disabled)
        if (focusable.length === 0) {
          return
        }
        const first = focusable[0]!
        const last = focusable[focusable.length - 1]!
        const active = document.activeElement as HTMLButtonElement | null

        if (event.shiftKey) {
          if (active === first || !focusable.includes(active as HTMLButtonElement)) {
            event.preventDefault()
            last.focus()
          }
        } else if (
          active === last ||
          !focusable.includes(active as HTMLButtonElement)
        ) {
          event.preventDefault()
          first.focus()
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      const explicitTarget = returnFocusTargetRef.current
      if (explicitTarget && explicitTarget.isConnected) {
        explicitTarget.focus()
      } else if (previousFocus && previousFocus.isConnected) {
        previousFocus.focus()
      }
    }
  }, [open])

  if (!open) {
    return null
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/35 px-4 backdrop-blur-[1px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onCancel()
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        className="w-full max-w-md rounded-sm border border-ink/25 bg-paper-soft p-5 text-left shadow-[0_18px_36px_-12px_rgba(36,28,21,0.38)]"
      >
        <div className="flex items-start gap-3">
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-ochre/45 bg-ochre/15 text-ginger-deep">
            <AlertTriangle className="h-4 w-4" aria-hidden="true" />
          </div>
          <div className="min-w-0 flex-1 space-y-1.5">
            <h2
              id={titleId}
              className="font-display text-lg font-bold tracking-wide text-ink"
            >
              {title}
            </h2>
            <p
              id={descriptionId}
              className="text-sm leading-relaxed text-ink-muted"
            >
              {description}
            </p>
          </div>
        </div>

        <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
          <Button
            ref={cancelButtonRef}
            variant="outline"
            size="sm"
            onClick={onCancel}
          >
            {cancelLabel}
          </Button>
          <Button
            ref={confirmButtonRef}
            variant="primary"
            size="sm"
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  )
}
