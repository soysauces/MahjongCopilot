/** Pure helpers shared across pages. */

export function cn(...parts: unknown[]): string {
  return parts.filter((part): part is string => typeof part === 'string' && part.length > 0).join(' ')
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[unit]}`
}

export function clampNumber(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min
  return Math.min(max, Math.max(min, value))
}

/** Parse a numeric form input, returning `fallback` for empty/NaN values. */
export function parseNumberInput(raw: string, fallback: number): number {
  if (raw.trim() === '') return fallback
  const value = Number(raw)
  return Number.isFinite(value) ? value : fallback
}

/**
 * Compute the minimal patch that turns `original` into `draft`.
 * Read-only fields (e.g. `mjapi_usage`) and unchanged fields are omitted.
 */
export function diffSettings<T extends object>(original: T, draft: T): Partial<T> {
  const patch: Partial<T> = {}
  for (const key of Object.keys(draft) as (keyof T)[]) {
    if (key === 'mjapi_usage') continue
    const before: unknown = original[key]
    const after: unknown = draft[key]
    const same =
      Array.isArray(before) && Array.isArray(after)
        ? before.length === after.length && before.every((item, i) => item === after[i])
        : before === after
    if (!same) patch[key] = after as T[keyof T]
  }
  return patch
}

/**
 * Extract the human message from a formatted backend log line
 * (`2026-01-01 12:00:00,000 INFO [Thread] logger:12 | message`).
 */
export function cleanLogMessage(message: string): string {
  const index = message.indexOf(' | ')
  if (index >= 0 && index + 3 < message.length) return message.slice(index + 3).trim()
  return message
}

export function formatCountdown(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds))
  const hours = Math.floor(safe / 3600)
  const minutes = Math.floor((safe % 3600) / 60)
  const seconds = safe % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`
}
