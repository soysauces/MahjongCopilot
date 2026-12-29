import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api } from './api'
import { ConfirmDialog } from './components/ConfirmDialog'
import { Toasts } from './components/Toasts'
import {
  IconDashboard,
  IconHelp,
  IconLoader,
  IconLogs,
  IconMoon,
  IconPower,
  IconSettings,
  IconSun,
  IconWifi,
  IconWifiOff,
  IconMonitor,
} from './components/icons'
import { Button, Spinner } from './components/ui'
import { useLive, type ConnectionState, type Live } from './hooks/useLive'
import { useTheme } from './hooks/useTheme'
import { I18nProvider, useI18n } from './i18n'
import { errorToastPayload } from './lib/errors'
import { cn } from './lib/utils'
import { PAGES, type Page } from './navigation'
import { Dashboard } from './pages/Dashboard'
import { Help } from './pages/Help'
import { Logs } from './pages/Logs'
import { Settings } from './pages/Settings'
import type { Meta, Settings as SettingsModel, SettingsPatch, SettingsResult, StatusLevel } from './types'

const CONNECTION_LABEL: Record<ConnectionState, string> = {
  connecting: 'CONNECTING',
  connected: 'CONNECTED',
  reconnecting: 'RECONNECTING',
  offline: 'OFFLINE',
}

const CONNECTION_DOT: Record<ConnectionState, string> = {
  connecting: 'bg-warn animate-pulse',
  connected: 'bg-ok',
  reconnecting: 'bg-warn animate-pulse',
  offline: 'bg-danger',
}

const STATUS_TONES: Record<StatusLevel, { dot: string; badge: string }> = {
  ok: { dot: 'bg-ok', badge: 'border-ok/30 bg-ok-soft text-ok' },
  ready: { dot: 'bg-brand', badge: 'border-brand/30 bg-brand-soft text-brand' },
  warn: { dot: 'bg-warn', badge: 'border-warn/30 bg-warn-soft text-warn' },
  error: { dot: 'bg-danger', badge: 'border-danger/30 bg-danger-soft text-danger' },
  idle: { dot: 'bg-ink-3', badge: 'border-line bg-surface-2 text-ink-2' },
}

function BootScreen({ error, onRetry }: { error: string | null; onRetry: () => void }) {
  return (
    <div className="mc-backdrop flex min-h-screen items-center justify-center bg-bg p-6">
      <div className="mc-card w-full max-w-sm rounded-2xl border border-line bg-surface p-6 text-center">
        <div className="mx-auto flex size-14 items-center justify-center rounded-2xl bg-gradient-to-br from-brand to-brand-600 font-emoji text-3xl text-white shadow-lg">
          🀄
        </div>
        <h1 className="mt-4 text-lg font-semibold text-ink">Mahjong Copilot</h1>
        {error === null ? (
          <p className="mt-2 flex items-center justify-center gap-2 text-sm text-ink-3">
            <Spinner /> Loading…
          </p>
        ) : (
          <>
            <p className="mt-2 text-sm break-words text-danger">{error}</p>
            <Button variant="primary" className="mt-4" onClick={onRetry}>
              Retry
            </Button>
          </>
        )}
      </div>
    </div>
  )
}

function Shell({
  meta,
  settings,
  live,
  page,
  onNavigate,
  onPatch,
  onSaved,
}: {
  meta: Meta
  settings: SettingsModel
  live: Live
  page: Page
  onNavigate: (page: Page) => void
  onPatch: (patch: SettingsPatch) => Promise<boolean>
  onSaved: (result: SettingsResult) => Promise<void>
}) {
  const { t } = useI18n()
  const theme = useTheme()
  const [exitOpen, setExitOpen] = useState(false)
  const [exiting, setExiting] = useState(false)

  const status = live.state.status
  const statusTone = STATUS_TONES[status?.status.level ?? 'idle']

  const requestExit = async () => {
    setExiting(true)
    try {
      await api.exit()
    } catch {
      /* the connection may drop while the backend shuts down */
    }
  }

  const navItems: { page: Page; label: string; icon: ReactNode }[] = [
    { page: 'dashboard', label: t('DASHBOARD'), icon: <IconDashboard /> },
    { page: 'logs', label: t('LOGS'), icon: <IconLogs /> },
    { page: 'settings', label: t('SETTINGS'), icon: <IconSettings /> },
    { page: 'help', label: t('HELP'), icon: <IconHelp /> },
  ]

  const themeIcon =
    theme.mode === 'light' ? <IconSun className="size-4" /> : theme.mode === 'dark' ? <IconMoon className="size-4" /> : <IconMonitor className="size-4" />

  const subtitles: Record<Page, string> = {
    dashboard: t('TAGLINE'),
    logs: meta.logFile ?? meta.logsDir,
    settings: t('SETTINGS_TIPS'),
    help: meta.website,
  }

  const titles: Record<Page, string> = {
    dashboard: t('DASHBOARD'),
    logs: t('LOGS'),
    settings: t('SETTINGS'),
    help: t('HELP'),
  }

  return (
    <div className="mc-backdrop min-h-screen bg-bg text-ink">
      <div className="mx-auto flex min-h-screen max-w-[1500px]">
        {/* Sidebar */}
        <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-line bg-surface/70 px-4 py-5 backdrop-blur-xl md:flex">
          <div className="flex items-center gap-3 px-1.5">
            <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand to-brand-600 font-emoji text-2xl text-white shadow-[0_8px_20px_-8px_var(--mc-brand)]">
              🀄
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold tracking-tight text-ink">{t('APP_TITLE')}</p>
              <p className="truncate text-[11px] text-ink-3">{t('TAGLINE')}</p>
            </div>
          </div>

          <nav className="mt-7 flex flex-col gap-1">
            {navItems.map((item) => (
              <button
                key={item.page}
                type="button"
                onClick={() => onNavigate(item.page)}
                className={cn(
                  'flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors',
                  page === item.page
                    ? 'bg-brand-soft font-semibold text-brand'
                    : 'font-medium text-ink-2 hover:bg-surface-2 hover:text-ink',
                )}
              >
                <span className="[&>svg]:size-[18px]">{item.icon}</span>
                {item.label}
              </button>
            ))}
          </nav>

          <div className="flex-1" />

          <div className="flex flex-col gap-3 rounded-2xl border border-line bg-surface-2 p-3.5">
            <div className="flex items-center gap-2 text-xs">
              <span className={cn('size-2 shrink-0 rounded-full', CONNECTION_DOT[live.connection])} />
              {live.connection === 'connected' ? (
                <IconWifi className="size-3.5 text-ok" />
              ) : (
                <IconWifiOff className="size-3.5 text-warn" />
              )}
              <span className="font-medium text-ink-2">{t(CONNECTION_LABEL[live.connection])}</span>
              <span className="ml-auto font-mono text-[11px] text-ink-3">v{meta.version}</span>
            </div>
            {meta.exitSupported && (
              <Button
                size="sm"
                variant="secondary"
                icon={<IconPower />}
                className="w-full text-danger hover:border-danger/40 hover:bg-danger-soft"
                onClick={() => setExitOpen(true)}
              >
                {t('EXIT')}
              </Button>
            )}
          </div>
        </aside>

        {/* Main column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-line bg-bg/80 px-4 backdrop-blur-xl md:px-8">
            <div className="min-w-0 flex-1">
              <h1 className="truncate text-lg font-semibold tracking-tight text-ink">{titles[page]}</h1>
              <p className="hidden truncate text-xs text-ink-3 sm:block">{subtitles[page]}</p>
            </div>

            {status && (
              <div
                className={cn(
                  'hidden max-w-[22rem] items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium sm:flex',
                  statusTone.badge,
                )}
              >
                <span className={cn('size-2 shrink-0 rounded-full', statusTone.dot)} />
                <span className="truncate">{status.status.text}</span>
              </div>
            )}

            <button
              type="button"
              onClick={theme.cycle}
              title={`theme: ${theme.mode}`}
              aria-label={`theme: ${theme.mode}`}
              className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-line bg-surface text-ink-2 transition hover:border-line-strong hover:text-ink"
            >
              {themeIcon}
            </button>

            {meta.exitSupported && (
              <button
                type="button"
                onClick={() => setExitOpen(true)}
                aria-label={t('EXIT')}
                title={t('EXIT')}
                className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-line bg-surface text-ink-2 transition hover:border-danger/40 hover:text-danger md:hidden"
              >
                <IconPower className="size-4" />
              </button>
            )}
          </header>

          {/* Mobile navigation */}
          <nav className="flex gap-1 overflow-x-auto border-b border-line px-3 py-2 md:hidden">
            {navItems.map((item) => (
              <button
                key={item.page}
                type="button"
                onClick={() => onNavigate(item.page)}
                className={cn(
                  'flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors',
                  page === item.page
                    ? 'bg-brand-soft text-brand'
                    : 'text-ink-2 hover:bg-surface-2',
                )}
              >
                <span className="[&>svg]:size-3.5">{item.icon}</span>
                {item.label}
              </button>
            ))}
          </nav>

          <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-5 md:px-8 md:py-6">
            <div key={page} className="mc-fade-up">
              {page === 'dashboard' && (
                <Dashboard
                  status={status}
                  settings={settings}
                  onPatch={onPatch}
                  onNavigate={onNavigate}
                  pushToast={live.pushToast}
                />
              )}
              {page === 'logs' && (
                <Logs logs={live.state.logs} onReload={live.reloadLogs} pushToast={live.pushToast} />
              )}
              {page === 'settings' && (
                <Settings
                  meta={meta}
                  settings={settings}
                  update={live.state.update}
                  onSaved={onSaved}
                  onUpdateState={live.setUpdate}
                  pushToast={live.pushToast}
                />
              )}
              {page === 'help' && (
                <Help
                  meta={meta}
                  help={live.state.help}
                  onHelp={live.setHelp}
                  pushToast={live.pushToast}
                />
              )}
            </div>
          </main>

          <footer className="px-4 pb-5 text-center text-[11px] text-ink-3 md:px-8">
            {t('CREDITS')}
          </footer>
        </div>
      </div>

      <Toasts toasts={live.toasts} onDismiss={live.dismissToast} />

      <ConfirmDialog
        open={exitOpen}
        title={t('EXIT')}
        message={t('EXIT_CONFIRM')}
        icon={<IconPower />}
        confirmLabel={t('EXIT')}
        busy={exiting}
        onConfirm={() => void requestExit()}
        onCancel={() => setExitOpen(false)}
      />

      {exiting && (
        <div className="fixed inset-0 z-[70] flex flex-col items-center justify-center gap-3 bg-bg/90 backdrop-blur">
          <IconLoader className="size-6 animate-spin text-brand" />
          <p className="text-sm font-medium text-ink-2">{t('EXITING')}</p>
        </div>
      )}
    </div>
  )
}

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null)
  const [settings, setSettings] = useState<SettingsModel | null>(null)
  const [bootError, setBootError] = useState<string | null>(null)
  const [retryNonce, setRetryNonce] = useState(0)
  const [page, setPage] = useState<Page>('dashboard')
  const live = useLive()
  const { pushToast } = live

  useEffect(() => {
    let cancelled = false
    Promise.all([api.meta(), api.settings()])
      .then(([metaResult, settingsResult]) => {
        if (cancelled) return
        setMeta(metaResult)
        setSettings(settingsResult)
        setBootError(null)
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setBootError(error instanceof Error ? error.message : String(error))
      })
    return () => {
      cancelled = true
    }
  }, [retryNonce])

  useEffect(() => {
    if (!meta) return
    document.title = meta.locale.strings['APP_TITLE'] ?? 'Mahjong Copilot'
    document.documentElement.lang = meta.locale.htmlLang
  }, [meta])

  const onPatch = useCallback(
    async (patch: SettingsPatch): Promise<boolean> => {
      try {
        const result = await api.patchSettings(patch)
        setSettings(result.settings)
        if ('language' in patch) {
          setMeta(await api.meta())
        }
        return true
      } catch (error) {
        const payload = errorToastPayload(error)
        pushToast(payload.level, payload.key, payload.detail)
        return false
      }
    },
    [pushToast],
  )

  const onSaved = useCallback(async (result: SettingsResult) => {
    setSettings(result.settings)
    setMeta(await api.meta())
  }, [])

  if (!meta || !settings) {
    return <BootScreen error={bootError} onRetry={() => setRetryNonce((value) => value + 1)} />
  }

  return (
    <I18nProvider locale={meta.locale}>
      <Shell
        meta={meta}
        settings={settings}
        live={live}
        page={PAGES.includes(page) ? page : 'dashboard'}
        onNavigate={setPage}
        onPatch={onPatch}
        onSaved={onSaved}
      />
    </I18nProvider>
  )
}
