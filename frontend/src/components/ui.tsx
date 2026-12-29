import { useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { clampNumber, cn } from '../lib/utils'
import { IconLoader } from './icons'

/* ------------------------------------------------------------------ Card */

export function Card({
  title,
  subtitle,
  icon,
  actions,
  children,
  className,
  bodyClassName,
}: {
  title?: ReactNode
  subtitle?: ReactNode
  icon?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
}) {
  return (
    <section
      className={cn(
        'mc-card flex min-w-0 flex-col rounded-2xl border border-line bg-surface',
        className,
      )}
    >
      {(title || actions) && (
        <header className="flex items-start gap-3 px-5 pt-5">
          {icon && (
            <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand [&>svg]:size-[18px]">
              {icon}
            </span>
          )}
          <div className="min-w-0 flex-1">
            {title && <h2 className="text-sm font-semibold tracking-tight text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs leading-relaxed text-ink-3">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cn('flex-1 p-5', title && 'pt-4', bodyClassName)}>{children}</div>
    </section>
  )
}

/* ---------------------------------------------------------------- Button */

type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger'
type ButtonSize = 'sm' | 'md'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  loading?: boolean
  icon?: ReactNode
}

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary:
    'bg-brand text-white shadow-[0_6px_16px_-8px_var(--mc-brand)] hover:bg-brand-600 active:brightness-95',
  secondary:
    'border border-line bg-surface-2 text-ink hover:border-line-strong hover:bg-surface-3',
  ghost: 'text-ink-2 hover:bg-surface-2 hover:text-ink',
  danger: 'bg-danger text-white hover:brightness-95',
}

const BUTTON_SIZES: Record<ButtonSize, string> = {
  sm: 'h-8 gap-1.5 rounded-lg px-2.5 text-xs',
  md: 'h-10 gap-2 rounded-xl px-4 text-sm',
}

export function Button({
  variant = 'secondary',
  size = 'md',
  loading = false,
  icon,
  className,
  children,
  disabled,
  type = 'button',
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={cn(
        'inline-flex shrink-0 items-center justify-center font-medium transition-all duration-150 outline-none',
        'focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2 focus-visible:ring-offset-bg',
        'disabled:opacity-50',
        BUTTON_VARIANTS[variant],
        BUTTON_SIZES[size],
        className,
      )}
      {...rest}
    >
      {loading ? (
        <IconLoader className="size-4 animate-spin" />
      ) : (
        icon && <span className="[&>svg]:size-4">{icon}</span>
      )}
      {children}
    </button>
  )
}

/* -------------------------------------------------------------- Toggle */

export function Toggle({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean
  onChange: (next: boolean) => void
  disabled?: boolean
  label?: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors duration-200 outline-none',
        'focus-visible:ring-2 focus-visible:ring-brand/40 focus-visible:ring-offset-2 focus-visible:ring-offset-surface',
        'disabled:opacity-50',
        checked ? 'bg-brand' : 'bg-line-strong',
      )}
    >
      <span
        className={cn(
          'inline-block size-[18px] rounded-full bg-white shadow-sm transition-transform duration-200',
          checked ? 'translate-x-[23px]' : 'translate-x-[3px]',
        )}
      />
    </button>
  )
}

/* --------------------------------------------------------------- Badge */

export type BadgeTone = 'neutral' | 'brand' | 'ok' | 'warn' | 'danger' | 'info'

const BADGE_TONES: Record<BadgeTone, string> = {
  neutral: 'bg-surface-3 text-ink-2',
  brand: 'bg-brand-soft text-brand',
  ok: 'bg-ok-soft text-ok',
  warn: 'bg-warn-soft text-warn',
  danger: 'bg-danger-soft text-danger',
  info: 'bg-info-soft text-info',
}

export function Badge({
  tone = 'neutral',
  children,
  className,
}: {
  tone?: BadgeTone
  children: ReactNode
  className?: string
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] leading-4 font-medium whitespace-nowrap',
        BADGE_TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  )
}

/* --------------------------------------------------------------- Alert */

const ALERT_TONES = {
  info: 'border-info/25 bg-info-soft text-info',
  warn: 'border-warn/25 bg-warn-soft text-warn',
  danger: 'border-danger/25 bg-danger-soft text-danger',
  ok: 'border-ok/25 bg-ok-soft text-ok',
} as const

export function Alert({
  tone = 'info',
  icon,
  title,
  children,
  actions,
  className,
}: {
  tone?: keyof typeof ALERT_TONES
  icon?: ReactNode
  title?: ReactNode
  children?: ReactNode
  actions?: ReactNode
  className?: string
}) {
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-3 rounded-xl border px-4 py-3 text-sm',
        ALERT_TONES[tone],
        className,
      )}
    >
      {icon && <span className="mt-0.5 shrink-0 [&>svg]:size-[18px]">{icon}</span>}
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={cn('leading-relaxed break-words', title && 'mt-0.5 opacity-90')}>{children}</div>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  )
}

/* --------------------------------------------------------------- Field */

export function Field({
  label,
  hint,
  children,
  className,
  htmlFor,
}: {
  label: ReactNode
  hint?: ReactNode
  children: ReactNode
  className?: string
  htmlFor?: string
}) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <label htmlFor={htmlFor} className="text-[13px] font-medium text-ink">
        {label}
      </label>
      {children}
      {hint && <p className="text-xs leading-relaxed text-ink-3">{hint}</p>}
    </div>
  )
}

export const INPUT_CLASS = cn(
  'h-10 w-full rounded-xl border border-line bg-surface-2 px-3 text-sm text-ink outline-none transition',
  'placeholder:text-ink-3 hover:border-line-strong',
  'focus:border-brand focus:ring-2 focus:ring-brand/25',
  'disabled:cursor-not-allowed disabled:opacity-60',
)

/** Numeric input that keeps a local text buffer so decimals can be typed naturally. */
export function NumberInput({
  id,
  value,
  onChange,
  min,
  max,
  step,
  disabled,
  className,
}: {
  id?: string
  value: number
  onChange: (next: number) => void
  min?: number
  max?: number
  step?: number
  disabled?: boolean
  className?: string
}) {
  const [text, setText] = useState(() => String(value))
  const [prevValue, setPrevValue] = useState(value)

  // Sync with external value changes during render (e.g. reset to defaults).
  if (prevValue !== value) {
    setPrevValue(value)
    setText((current) => (Number(current) === value ? current : String(value)))
  }

  const handleChange = (raw: string) => {
    setText(raw)
    if (raw.trim() === '') return
    const parsed = Number(raw)
    if (!Number.isFinite(parsed)) return
    onChange(clampNumber(parsed, min ?? -Infinity, max ?? Infinity))
  }

  const handleBlur = () => {
    if (text.trim() === '' || !Number.isFinite(Number(text))) {
      setText(String(value))
      return
    }
    const clamped = clampNumber(Number(text), min ?? -Infinity, max ?? Infinity)
    if (clamped !== value) onChange(clamped)
    setText(String(clamped))
  }

  return (
    <input
      id={id}
      type="number"
      inputMode="decimal"
      value={text}
      min={min}
      max={max}
      step={step ?? 'any'}
      disabled={disabled}
      onChange={(event) => handleChange(event.target.value)}
      onBlur={handleBlur}
      onKeyDown={(event) => {
        if (event.key === 'Enter') event.currentTarget.blur()
      }}
      className={cn(INPUT_CLASS, className)}
    />
  )
}

export function Spinner({ className }: { className?: string }) {
  return <IconLoader className={cn('size-4 animate-spin', className)} />
}

export function ProgressBar({ percent, className }: { percent: number; className?: string }) {
  return (
    <div className={cn('h-2 w-full overflow-hidden rounded-full bg-surface-3', className)}>
      <div
        className="h-full rounded-full bg-brand transition-[width] duration-300"
        style={{ width: `${Math.max(0, Math.min(100, percent))}%` }}
      />
    </div>
  )
}

export function EmptyState({
  icon,
  title,
  hint,
  className,
}: {
  icon?: ReactNode
  title: ReactNode
  hint?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-2 py-8 text-center', className)}>
      {icon && (
        <span className="flex size-12 items-center justify-center rounded-2xl bg-surface-3 text-ink-3 [&>svg]:size-6">
          {icon}
        </span>
      )}
      <p className="text-sm font-medium text-ink-2">{title}</p>
      {hint && <p className="max-w-sm text-xs leading-relaxed text-ink-3">{hint}</p>}
    </div>
  )
}
