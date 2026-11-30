import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  X,
} from 'lucide-react'
import { PawStampIcon } from '@/components/cat/CatDoodles'
import {
  TOAST_VARIANTS,
  useToastStore,
  type ToastVariant,
} from '@/store/toastStore'
import { cn } from '@/utils/cn'

const VARIANT_CLASSES: Record<ToastVariant, string> = {
  [TOAST_VARIANTS.INFO]: 'border-ink/35 bg-paper-soft text-ink',
  [TOAST_VARIANTS.SUCCESS]: 'border-moss/50 bg-paper-soft text-ink',
  [TOAST_VARIANTS.WARNING]: 'border-ochre/60 bg-paper-soft text-ink',
  [TOAST_VARIANTS.ERROR]: 'border-brick/60 bg-paper-soft text-ink',
}

function ToastIcon({ variant }: { variant: ToastVariant }) {
  switch (variant) {
    case TOAST_VARIANTS.SUCCESS:
      return (
        <CheckCircle2
          className="h-5 w-5 shrink-0 text-moss"
          aria-hidden="true"
        />
      )
    case TOAST_VARIANTS.WARNING:
      return (
        <AlertTriangle
          className="h-5 w-5 shrink-0 text-ochre"
          aria-hidden="true"
        />
      )
    case TOAST_VARIANTS.ERROR:
      return (
        <AlertCircle
          className="h-5 w-5 shrink-0 text-brick"
          aria-hidden="true"
        />
      )
    default:
      return <PawStampIcon className="h-5 w-5 shrink-0 text-ginger" />
  }
}

export function ToastViewport() {
  const toasts = useToastStore((state) => state.toasts)
  const dismissToast = useToastStore((state) => state.dismissToast)

  if (toasts.length === 0) {
    return null
  }

  return (
    <aside
      aria-label="Notifications"
      className="pointer-events-none fixed right-4 top-18 z-50 flex w-full max-w-sm flex-col gap-2.5"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          role="status"
          className={cn(
            'pointer-events-auto flex items-start gap-3 rounded-sm border p-3.5 shadow-[0_8px_20px_-6px_rgba(36,28,21,0.22)]',
            VARIANT_CLASSES[toast.variant],
          )}
        >
          <ToastIcon variant={toast.variant} />
          <div className="min-w-0 flex-1">
            <p className="font-mono text-xs font-bold uppercase tracking-wider text-ink">
              {toast.title}
            </p>
            {toast.description ? (
              <p className="mt-1 text-xs text-ink-muted">{toast.description}</p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={() => dismissToast(toast.id)}
            aria-label="Dismiss notification"
            className="rounded-md p-1 text-ink-muted hover:bg-paper-warm hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      ))}
    </aside>
  )
}
