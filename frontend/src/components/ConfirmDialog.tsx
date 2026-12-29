import { useEffect, type ReactNode } from 'react'
import { useI18n } from '../i18n'
import { Button } from './ui'

/** Small modal confirmation used for destructive actions (exit, reset defaults). */
export function ConfirmDialog({
  open,
  title,
  message,
  icon,
  confirmLabel,
  cancelLabel,
  tone = 'danger',
  busy = false,
  onConfirm,
  onCancel,
}: {
  open: boolean
  title: ReactNode
  message?: ReactNode
  icon?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  tone?: 'danger' | 'primary'
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const { t } = useI18n()

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) onCancel()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, busy, onCancel])

  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/45 p-4 backdrop-blur-sm"
      onClick={() => !busy && onCancel()}
    >
      <div
        role="dialog"
        aria-modal="true"
        className="mc-pop mc-card w-full max-w-sm rounded-2xl border border-line bg-surface p-5"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start gap-3">
          {icon && (
            <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-danger-soft text-danger [&>svg]:size-5">
              {icon}
            </span>
          )}
          <div className="min-w-0 flex-1">
            <h3 className="text-base font-semibold text-ink">{title}</h3>
            {message && <p className="mt-1 text-sm leading-relaxed text-ink-2">{message}</p>}
          </div>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={onCancel} disabled={busy}>
            {cancelLabel ?? t('CANCEL')}
          </Button>
          <Button variant={tone} size="sm" onClick={onConfirm} loading={busy}>
            {confirmLabel ?? t('CONFIRM')}
          </Button>
        </div>
      </div>
    </div>
  )
}
