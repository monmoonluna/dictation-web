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

const MAX_VISIBLE_TOASTS = 5

let toastCounter = 0
const activeTimers = new Map<string, number>()

function createToastId(): string {
  toastCounter += 1
  return `toast-${Date.now()}-${toastCounter}`
}

function clearTimer(id: string): void {
  const timerId = activeTimers.get(id)
  if (timerId !== undefined) {
    if (typeof window !== 'undefined') {
      window.clearTimeout(timerId)
    }
    activeTimers.delete(id)
  }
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
    set((state) => {
      const nextToasts = [...state.toasts, { id, title, description, variant }]
      if (nextToasts.length > MAX_VISIBLE_TOASTS) {
        const evicted = nextToasts.slice(
          0,
          nextToasts.length - MAX_VISIBLE_TOASTS,
        )
        evicted.forEach((toast) => clearTimer(toast.id))
        return { toasts: nextToasts.slice(-MAX_VISIBLE_TOASTS) }
      }
      return { toasts: nextToasts }
    })

    if (durationMs > 0 && typeof window !== 'undefined') {
      const timerId = window.setTimeout(() => {
        activeTimers.delete(id)
        get().dismissToast(id)
      }, durationMs)
      activeTimers.set(id, timerId)
    }

    return id
  },
  dismissToast: (id) => {
    clearTimer(id)
    set((state) => ({
      toasts: state.toasts.filter((toast) => toast.id !== id),
    }))
  },
  clearToasts: () => {
    activeTimers.forEach((timerId) => {
      if (typeof window !== 'undefined') {
        window.clearTimeout(timerId)
      }
    })
    activeTimers.clear()
    set({ toasts: [] })
  },
}))
