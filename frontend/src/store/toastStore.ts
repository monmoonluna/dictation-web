import { create } from 'zustand'

export const TOAST_VARIANTS = {
  INFO: 'info',
  SUCCESS: 'success',
  WARNING: 'warning',
  ERROR: 'error',
} as const

export type ToastVariant = (typeof TOAST_VARIANTS)[keyof typeof TOAST_VARIANTS]

export interface ToastItem {
  id: string
  title: string
  description?: string
  variant: ToastVariant
}

export interface PushToastInput {
  title: string
  description?: string
  variant?: ToastVariant
  durationMs?: number
}

interface ToastState {
  toasts: ToastItem[]
  pushToast: (input: PushToastInput) => string
  dismissToast: (id: string) => void
  clearToasts: () => void
}

let toastCounter = 0

function createToastId(): string {
  toastCounter += 1
  return `toast-${Date.now()}-${toastCounter}`
}

export const useToastStore = create<ToastState>((set, get) => ({
  toasts: [],
  pushToast: ({
    title,
    description,
    variant = TOAST_VARIANTS.INFO,
    durationMs = 4500,
  }) => {
    const id = createToastId()
    set((state) => ({
      toasts: [...state.toasts, { id, title, description, variant }],
    }))

    if (durationMs > 0 && typeof window !== 'undefined') {
      window.setTimeout(() => {
        get().dismissToast(id)
      }, durationMs)
    }

    return id
  },
  dismissToast: (id) =>
    set((state) => ({
      toasts: state.toasts.filter((toast) => toast.id !== id),
    })),
  clearToasts: () => set({ toasts: [] }),
}))
