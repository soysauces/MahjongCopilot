import { useEffect } from 'react'
import { useI18n } from '../i18n'
import { cn } from '../lib/utils'
import type { ToastMessage } from '../types'
import { IconAlert, IconCheck, IconInfo, IconX } from './icons'

const AUTO_DISMISS_MS = 6000

function toneFor(level: string): { wrap: string; iconWrap: string; icon: typeof IconInfo } {
  switch (level) {
    case 'error':
      return { wrap: 'border-danger/30', iconWrap: 'bg-danger-soft text-danger', icon: IconAlert }
    case 'warn':
    case 'warning':
      return { wrap: 'border-warn/30', iconWrap: 'bg-warn-soft text-warn', icon: IconAlert }
    case 'success':
    case 'ok':
      return { wrap: 'border-ok/30', iconWrap: 'bg-ok-soft text-ok', icon: IconCheck }
    default:
      return { wrap: 'border-line', iconWrap: 'bg-info-soft text-info', icon: IconInfo }
  }
}

function ToastItem({ toast, onDismiss }: { toast: ToastMessage; onDismiss: (id: number) => void }) {
  const { t } = useI18n()
  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(toast.id), AUTO_DISMISS_MS)
    return () => window.clearTimeout(timer)
  }, [toast.id, onDismiss])

  const tone = toneFor(toast.level)
  const Icon = tone.icon
  const text = toast.key ? t(toast.key) : toast.detail || t('UNKNOWN')
  const showDetail = toast.key !== '' && toast.detail !== '' && toast.detail !== toast.key && toast.detail !== text

  return (
    <div
      role="status"
      className={cn(
        'mc-fade-up mc-card pointer-events-auto flex items-start gap-3 rounded-xl border bg-surface p-3.5',
        tone.wrap,
      )}
    >
      <span className={cn('flex size-8 shrink-0 items-center justify-center rounded-lg', tone.iconWrap)}>
        <Icon className="size-4" />
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <p className="text-sm font-medium break-words text-ink">{text}</p>
        {showDetail && (
          <p className="mt-0.5 text-xs leading-relaxed break-words text-ink-3">{toast.detail}</p>
        )}
      </div>
      <button
        type="button"
        onClick={() => onDismiss(toast.id)}
        aria-label="close"
        className="rounded-lg p-1 text-ink-3 transition hover:bg-surface-2 hover:text-ink"
      >
        <IconX className="size-3.5" />
      </button>
    </div>
  )
}

export function Toasts({
  toasts,
  onDismiss,
}: {
  toasts: ToastMessage[]
  onDismiss: (id: number) => void
}) {
  return (
    <div className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-[22rem] max-w-[calc(100vw-2rem)] flex-col gap-2">
      {toasts.map((toast) => (
        <ToastItem key={toast.id} toast={toast} onDismiss={onDismiss} />
      ))}
    </div>
  )
}
