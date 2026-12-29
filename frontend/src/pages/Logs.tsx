import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { IconFolder, IconRefresh, IconTerminal } from '../components/icons'
import { Badge, Button, Card, EmptyState, Toggle } from '../components/ui'
import { useI18n } from '../i18n'
import { errorToastPayload } from '../lib/errors'
import { cleanLogMessage, cn } from '../lib/utils'
import type { LogEntry } from '../types'

const LEVEL_TONES: Record<string, string> = {
  DEBUG: 'text-slate-400',
  INFO: 'text-sky-300',
  WARNING: 'text-amber-300',
  WARN: 'text-amber-300',
  ERROR: 'text-rose-400',
  CRITICAL: 'text-rose-300 font-semibold',
}

const LEVEL_BADGES: Record<string, string> = {
  DEBUG: 'bg-slate-500/20 text-slate-300',
  INFO: 'bg-sky-500/20 text-sky-300',
  WARNING: 'bg-amber-500/20 text-amber-300',
  WARN: 'bg-amber-500/20 text-amber-300',
  ERROR: 'bg-rose-500/20 text-rose-300',
  CRITICAL: 'bg-rose-500/30 text-rose-200',
}

export function Logs({
  logs,
  onReload,
  pushToast,
}: {
  logs: LogEntry[]
  onReload: () => Promise<void>
  pushToast: (level: string, key: string, detail?: string) => void
}) {
  const { t } = useI18n()
  const [autoScroll, setAutoScroll] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const scrollRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!autoScroll) return
    const node = scrollRef.current
    if (node !== null) node.scrollTop = node.scrollHeight
  }, [logs, autoScroll])

  const refresh = async () => {
    setRefreshing(true)
    try {
      await onReload()
    } catch (error) {
      const payload = errorToastPayload(error)
      pushToast(payload.level, payload.key, payload.detail)
    } finally {
      setRefreshing(false)
    }
  }

  const openLogFile = async () => {
    try {
      await api.open('logfile')
    } catch (error) {
      const payload = errorToastPayload(error)
      pushToast(payload.level, payload.key, payload.detail)
    }
  }

  const counts = useMemo(() => {
    const result: Record<string, number> = { ERROR: 0, WARNING: 0 }
    for (const entry of logs) {
      const level = entry.level.toUpperCase()
      if (level in result) result[level] += 1
    }
    return result
  }, [logs])

  return (
    <Card
      title={t('LOGS')}
      icon={<IconTerminal />}
      bodyClassName="p-3 pt-3 sm:p-4 sm:pt-3"
      actions={
        <div className="flex flex-wrap items-center justify-end gap-2">
          {counts.ERROR > 0 && <Badge tone="danger">ERROR {counts.ERROR}</Badge>}
          {counts.WARNING > 0 && <Badge tone="warn">WARN {counts.WARNING}</Badge>}
          <label className="flex items-center gap-2 text-xs text-ink-2">
            {t('AUTO_SCROLL')}
            <Toggle checked={autoScroll} onChange={setAutoScroll} label={t('AUTO_SCROLL')} />
          </label>
          <Button size="sm" variant="secondary" icon={<IconRefresh />} loading={refreshing} onClick={refresh}>
            {t('REFRESH')}
          </Button>
          <Button size="sm" variant="secondary" icon={<IconFolder />} onClick={openLogFile}>
            {t('OPEN_LOG_FILE')}
          </Button>
        </div>
      }
    >
      <div
        ref={scrollRef}
        className="mc-terminal h-[calc(100vh-16rem)] min-h-80 overflow-auto rounded-xl border border-black/40 p-3 font-mono text-[12.5px] leading-relaxed"
      >
        {logs.length === 0 ? (
          <div className="flex h-full items-center justify-center text-slate-500">
            <EmptyState icon={<IconTerminal />} title={t('NO_LOGS')} />
          </div>
        ) : (
          <div className="flex flex-col">
            {logs.map((entry, index) => {
              const level = entry.level.toUpperCase()
              const message = entry.message
                ? cleanLogMessage(entry.message)
                : `${entry.time} ${entry.level} ${entry.name}`
              return (
                <div
                  key={`${entry.timestamp}-${index}`}
                  title={entry.message}
                  className="flex items-start gap-2 rounded px-1.5 py-[3px] hover:bg-white/[0.04]"
                >
                  <span className="shrink-0 text-slate-500 tabular-nums">
                    {entry.time || new Date(entry.timestamp * 1000).toLocaleTimeString()}
                  </span>
                  <span
                    className={cn(
                      'mt-[1px] w-14 shrink-0 rounded px-1 text-center text-[10.5px] leading-4 font-semibold tracking-wide',
                      LEVEL_BADGES[level] ?? 'bg-slate-500/20 text-slate-300',
                    )}
                  >
                    {entry.level}
                  </span>
                  <span className={cn('min-w-0 flex-1 break-words whitespace-pre-wrap', LEVEL_TONES[level] ?? 'text-slate-300')}>
                    {message}
                  </span>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </Card>
  )
}
