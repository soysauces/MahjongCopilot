import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from '../api'
import { Tile } from '../components/Tile'
import {
  IconAlert,
  IconClock,
  IconCpu,
  IconEye,
  IconGlobe,
  IconPlay,
  IconRefresh,
  IconRepeat,
  IconShield,
  IconSparkles,
  IconStop,
  IconTerminal,
  IconTimer,
  IconX,
  IconZap,
} from '../components/icons'
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  INPUT_CLASS,
  Spinner,
  Toggle,
} from '../components/ui'
import { useI18n } from '../i18n'
import { errorToastPayload } from '../lib/errors'
import { cn, formatCountdown } from '../lib/utils'
import type { Page } from '../navigation'
import { formatScore, seatWindFor, sortTiles, tileGlyph } from '../tiles'
import type { GameInfo, Settings, SettingsPatch, Status } from '../types'

const GAME_MODE_CODES = ['4E', '4S', '3E', '3S']

type DotTone = 'ok' | 'warn' | 'danger' | 'idle'

const DOT_CLASSES: Record<DotTone, string> = {
  ok: 'bg-ok',
  warn: 'bg-warn',
  danger: 'bg-danger',
  idle: 'bg-ink-3',
}

function StatTile({
  icon,
  label,
  value,
  sub,
  tone,
}: {
  icon: ReactNode
  label: string
  value: string
  sub?: string
  tone: DotTone
}) {
  return (
    <div className="mc-card flex min-w-0 items-center gap-3 rounded-2xl border border-line bg-surface px-4 py-3.5">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-2 text-ink-2 [&>svg]:size-[19px]">
        {icon}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-xs text-ink-3">{label}</p>
        <p className="mt-0.5 flex items-center gap-1.5 text-sm font-semibold text-ink">
          <span className={cn('size-2 shrink-0 rounded-full', DOT_CLASSES[tone])} />
          <span className="truncate">{value}</span>
        </p>
        {sub && <p className="mt-0.5 truncate text-[11px] text-ink-3">{sub}</p>}
      </div>
    </div>
  )
}

function RoundHeader({ info }: { info: GameInfo }) {
  const { t, mjai } = useI18n()
  const modeLabel =
    info.mode === '4P' ? t('MODE_4P') : info.mode === '3P' ? t('MODE_3P') : null
  return (
    <div className="flex flex-wrap items-center gap-2">
      {info.bakaze && (
        <Badge tone="brand" className="text-xs">
          {mjai(info.bakaze)}
          {info.kyoku ?? ''}
          {t('KYOKU')}
        </Badge>
      )}
      {info.honba !== null && (
        <Badge tone="neutral" className="text-xs">
          {info.honba}
          {t('HONBA')}
        </Badge>
      )}
      {modeLabel && <Badge tone="info">{modeLabel}</Badge>}
      {info.self_reached && <Badge tone="warn">{t('REACHED')}</Badge>}
    </div>
  )
}

function GameInfoCard({ status }: { status: Status | null }) {
  const { t, mjai } = useI18n()
  const info = status?.game_info ?? null

  return (
    <Card title={t('GAME_INFO')} icon={<IconSparkles />} className="xl:col-span-5">
      {info === null ? (
        <EmptyState icon={<IconSparkles />} title={t('WAITING_FOR_GAME')} hint={t('GAME_INFO_HINT')} />
      ) : (
        <div className="flex flex-col gap-4">
          <RoundHeader info={info} />

          {info.dora_markers.length > 0 && (
            <div>
              <p className="mb-1.5 text-xs font-medium text-ink-3">{t('DORA')}</p>
              <div className="flex flex-wrap gap-1.5">
                {info.dora_markers.map((tile, i) => (
                  <Tile key={`${tile}-${i}`} tile={tile} size="sm" />
                ))}
              </div>
            </div>
          )}

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <p className="text-xs font-medium text-ink-3">{t('HAND')}</p>
              {info.my_tsumohai && (
                <span className="text-[11px] font-medium text-brand">{t('TSUMO_TILE')}</span>
              )}
            </div>
            <div className="flex flex-wrap items-end gap-1.5">
              {sortTiles(info.my_tehai).map((tile, i) => (
                <Tile key={`${tile}-${i}`} tile={tile} size="md" />
              ))}
              {info.my_tsumohai && (
                <span className="ml-1.5 border-l-2 border-dashed border-line-strong pl-2.5">
                  <Tile tile={info.my_tsumohai} size="md" className="ring-2 ring-brand/45" />
                </span>
              )}
            </div>
          </div>

          {info.scores.length > 0 && (
            <div>
              <p className="mb-1.5 text-xs font-medium text-ink-3">{t('SCORES')}</p>
              <div className="flex flex-col gap-1.5">
                {info.scores.map((score, seat) => {
                  const isSelf = seat === info.self_seat
                  const wind = seatWindFor(seat, info.self_seat, info.jikaze, info.scores.length)
                  const dealer = wind === info.bakaze
                  const reached = info.player_reached[seat] ?? false
                  return (
                    <div
                      key={seat}
                      className={cn(
                        'flex items-center gap-2 rounded-xl border px-2.5 py-1.5',
                        isSelf ? 'border-brand/35 bg-brand-soft/70' : 'border-line bg-surface-2',
                      )}
                    >
                      <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-surface font-emoji text-[17px] leading-none text-ink shadow-sm">
                        {tileGlyph(wind)}
                      </span>
                      <span className="text-sm font-medium text-ink">{mjai(wind) || '—'}</span>
                      {isSelf && <Badge tone="brand">{t('SELF')}</Badge>}
                      {dealer && <Badge tone="warn">{t('DEALER')}</Badge>}
                      {reached && <Badge tone="info">{t('REACHED')}</Badge>}
                      <span className="ml-auto font-mono text-sm font-semibold tabular-nums text-ink">
                        {formatScore(score)}
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </Card>
  )
}

function GuideCard({
  status,
  onNavigate,
}: {
  status: Status | null
  onNavigate: (page: Page) => void
}) {
  const { t } = useI18n()
  const guide = status?.guide ?? null
  const bot = status?.bot
  const botUnavailable = bot !== undefined && !bot.created && !bot.loading

  return (
    <Card
      title={t('AI_OUTPUT')}
      icon={<IconSparkles />}
      className="xl:col-span-7"
      actions={
        <>
          {status?.game_syncing && (
            <Badge tone="info">
              <Spinner className="size-3" /> {t('SYNCING')}
            </Badge>
          )}
          {status?.bot_calculating && (
            <Badge tone="warn">
              <Spinner className="size-3" /> {t('CALCULATING')}
            </Badge>
          )}
        </>
      }
    >
      {guide ? (
        <div className="flex flex-col gap-4">
          <div>
            <p className="mb-1.5 text-[11px] font-semibold tracking-wider text-brand uppercase">
              {t('BEST_ACTION')}
            </p>
            <div className="rounded-2xl border border-brand/25 bg-gradient-to-br from-brand-soft via-surface to-info-soft/50 px-5 py-5">
              <p className="text-2xl font-semibold tracking-tight break-words text-ink sm:text-[28px]">
                {guide.text}
              </p>
            </div>
          </div>
          {guide.options.length > 0 && (
            <div>
              <p className="mb-2 text-xs font-medium text-ink-3">{t('ALTERNATIVES')}</p>
              <div className="flex flex-col gap-2.5">
                {guide.options.map((option, index) => {
                  const percent = Math.max(0, Math.min(100, option.probability * 100))
                  return (
                    <div key={`${option.label}-${index}`}>
                      <div className="mb-1 flex items-baseline justify-between gap-3">
                        <span className="truncate text-sm text-ink">{option.label}</span>
                        <span className="shrink-0 font-mono text-xs tabular-nums text-ink-2">
                          {percent.toFixed(1)}%
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-3">
                        <div
                          className={cn(
                            'h-full rounded-full transition-[width] duration-300',
                            index === 0 ? 'bg-brand' : 'bg-ink-3/55',
                          )}
                          style={{ width: `${Math.max(2, percent)}%` }}
                        />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      ) : botUnavailable ? (
        <Alert
          tone="warn"
          icon={<IconCpu />}
          title={t('MODEL_NOT_LOADED')}
          actions={
            <Button size="sm" variant="secondary" onClick={() => onNavigate('settings')}>
              {t('SETTINGS')}
            </Button>
          }
        >
          {t('RELOAD_MODEL_HINT')}
        </Alert>
      ) : (
        <EmptyState
          icon={<IconSparkles />}
          title={t('WAITING_FOR_GUIDANCE')}
          hint={t('WAITING_FOR_GUIDANCE_HINT')}
        />
      )}
    </Card>
  )
}

function AutoJoinTimer({
  active,
  onPatch,
  pushToast,
}: {
  active: boolean
  onPatch: (patch: SettingsPatch) => Promise<boolean>
  pushToast: (level: string, key: string, detail?: string) => void
}) {
  const { t } = useI18n()
  const [hours, setHours] = useState(0)
  const [minutes, setMinutes] = useState(5)
  const [seconds, setSeconds] = useState(0)
  const [remaining, setRemaining] = useState<number | null>(null)
  const [wasActive, setWasActive] = useState(active)

  // Turning auto-join off cancels a running timer (state adjustment during render).
  if (wasActive !== active) {
    setWasActive(active)
    if (!active && remaining !== null) setRemaining(null)
  }

  const stop = useCallback(() => setRemaining(null), [])

  // Countdown tick; switches auto-join off once the countdown reaches zero.
  useEffect(() => {
    if (remaining === null) return
    const timer = window.setTimeout(() => {
      if (remaining <= 1) {
        setRemaining(null)
        void onPatch({ auto_join_game: false }).then((ok) => {
          if (ok) pushToast('info', 'TOAST_AUTOJOIN_OFF')
        })
      } else {
        setRemaining(remaining - 1)
      }
    }, 1000)
    return () => window.clearTimeout(timer)
  }, [remaining, onPatch, pushToast])

  const total = hours * 3600 + minutes * 60 + seconds
  const running = remaining !== null

  return (
    <div className="rounded-xl border border-line bg-surface-2 p-4">
      <div className="mb-2 flex items-center gap-2">
        <IconTimer className="size-4 text-brand" />
        <span className="text-sm font-medium text-ink">{t('AUTO_JOIN_TIMER')}</span>
        <span className="text-xs text-ink-3">{t('TIMER_HINT')}</span>
      </div>
      {running ? (
        <div className="flex items-center gap-3">
          <span className="font-mono text-2xl font-semibold tabular-nums text-ink">
            {formatCountdown(remaining ?? 0)}
          </span>
          <Button size="sm" variant="secondary" icon={<IconStop />} onClick={stop}>
            {t('TIMER_STOP')}
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <Field label={t('TIMER_HOURS')} className="w-20" htmlFor="timer-h">
            <input
              id="timer-h"
              type="number"
              min={0}
              max={23}
              value={hours}
              onChange={(e) => setHours(Math.max(0, Math.min(23, Number(e.target.value) || 0)))}
              className={INPUT_CLASS}
            />
          </Field>
          <Field label={t('TIMER_MINUTES')} className="w-20" htmlFor="timer-m">
            <input
              id="timer-m"
              type="number"
              min={0}
              max={59}
              value={minutes}
              onChange={(e) => setMinutes(Math.max(0, Math.min(59, Number(e.target.value) || 0)))}
              className={INPUT_CLASS}
            />
          </Field>
          <Field label={t('TIMER_SECONDS')} className="w-20" htmlFor="timer-s">
            <input
              id="timer-s"
              type="number"
              min={0}
              max={59}
              value={seconds}
              onChange={(e) => setSeconds(Math.max(0, Math.min(59, Number(e.target.value) || 0)))}
              className={INPUT_CLASS}
            />
          </Field>
          <Button
            size="md"
            variant="primary"
            icon={<IconPlay />}
            disabled={total <= 0}
            onClick={() => setRemaining(total)}
          >
            {t('TIMER_START')}
          </Button>
        </div>
      )}
    </div>
  )
}

function QuickControls({
  status,
  settings,
  onPatch,
  pushToast,
}: {
  status: Status | null
  settings: Settings
  onPatch: (patch: SettingsPatch) => Promise<boolean>
  pushToast: (level: string, key: string, detail?: string) => void
}) {
  const { t, list } = useI18n()
  const [browserBusy, setBrowserBusy] = useState(false)

  const browserRunning = status?.browser.running ?? false
  const proxyClient = status?.client_type === 'proxy'

  const startBrowser = async () => {
    setBrowserBusy(true)
    try {
      await api.startBrowser()
      pushToast('info', 'TOAST_BROWSER_STARTING')
    } catch (error) {
      const payload = errorToastPayload(error)
      pushToast(payload.level, payload.key, payload.detail)
    } finally {
      setBrowserBusy(false)
    }
  }

  const stopBrowser = async () => {
    setBrowserBusy(true)
    try {
      await api.stopBrowser()
    } catch (error) {
      const payload = errorToastPayload(error)
      pushToast(payload.level, payload.key, payload.detail)
    } finally {
      setBrowserBusy(false)
    }
  }

  const toggle = async (
    key: 'enable_overlay' | 'enable_automation' | 'auto_join_game',
    next: boolean,
    toastOn: string,
    toastOff: string,
  ) => {
    const ok = await onPatch({ [key]: next })
    if (ok) pushToast('success', next ? toastOn : toastOff)
  }

  const levels = list('GAME_LEVELS')
  const modes = list('GAME_MODES')

  return (
    <Card title={t('CONTROLS')} icon={<IconZap />} className="xl:col-span-7">
      <div className="flex flex-col gap-5">
        {/* Browser */}
        <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-4 sm:flex-row sm:items-center">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  'size-2 shrink-0 rounded-full',
                  browserRunning ? 'bg-ok' : 'bg-ink-3',
                )}
              />
              <p className="text-sm font-medium text-ink">
                {browserRunning ? t('BROWSER') : t('BROWSER_STOPPED')}
              </p>
              {browserRunning && status?.browser.title && (
                <span className="truncate text-xs text-ink-3">{status.browser.title}</span>
              )}
            </div>
            <p className="mt-1 text-xs leading-relaxed text-ink-3">
              {proxyClient ? t('ERR_PROXY_CLIENT_ACTIVE') : t('START_BROWSER_HINT')}
            </p>
          </div>
          {browserRunning ? (
            <Button
              size="md"
              variant="secondary"
              icon={<IconStop />}
              loading={browserBusy}
              onClick={stopBrowser}
            >
              {t('STOP_BROWSER')}
            </Button>
          ) : (
            <Button
              size="md"
              variant="primary"
              icon={<IconGlobe />}
              loading={browserBusy}
              disabled={proxyClient}
              onClick={startBrowser}
            >
              {t('START_BROWSER')}
            </Button>
          )}
        </div>

        {/* Toggles */}
        <div className="flex flex-col divide-y divide-line">
          <div className="flex items-center gap-3 py-3 first:pt-0">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-info-soft text-info">
              <IconEye className="size-[18px]" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-ink">{t('WEB_OVERLAY')}</p>
              <p className="mt-0.5 text-xs leading-relaxed text-ink-3">{t('OVERLAY_HINT')}</p>
            </div>
            <Toggle
              checked={settings.enable_overlay}
              label={t('WEB_OVERLAY')}
              onChange={(next) =>
                void toggle('enable_overlay', next, 'TOAST_OVERLAY_ON', 'TOAST_OVERLAY_OFF')
              }
            />
          </div>

          <div className="flex items-center gap-3 py-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand">
              <IconZap className="size-[18px]" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-ink">{t('AUTOPLAY')}</p>
              <p className="mt-0.5 text-xs leading-relaxed text-ink-3">{t('AUTOPLAY_HINT')}</p>
            </div>
            <Toggle
              checked={settings.enable_automation}
              label={t('AUTOPLAY')}
              onChange={(next) =>
                void toggle('enable_automation', next, 'TOAST_AUTOPLAY_ON', 'TOAST_AUTOPLAY_OFF')
              }
            />
          </div>

          <div className="py-3 last:pb-0">
            <div className="flex items-center gap-3">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-warn-soft text-warn">
                <IconRepeat className="size-[18px]" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-ink">{t('AUTO_JOIN_GAME')}</p>
                <p className="mt-0.5 text-xs leading-relaxed text-ink-3">{t('AUTO_JOIN_HINT')}</p>
              </div>
              <Toggle
                checked={settings.auto_join_game}
                label={t('AUTO_JOIN_GAME')}
                onChange={(next) =>
                  void toggle('auto_join_game', next, 'TOAST_AUTOJOIN_ON', 'TOAST_AUTOJOIN_OFF')
                }
              />
            </div>

            {settings.auto_join_game && (
              <div className="mt-3 flex flex-col gap-3 pl-0 sm:pl-12">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label={t('AUTO_JOIN_LEVEL')} htmlFor="auto-join-level">
                    <select
                      id="auto-join-level"
                      value={settings.auto_join_level}
                      onChange={(e) => void onPatch({ auto_join_level: Number(e.target.value) })}
                      className={INPUT_CLASS}
                    >
                      {levels.map((label, index) => (
                        <option key={label} value={index}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label={t('AUTO_JOIN_MODE')} htmlFor="auto-join-mode">
                    <select
                      id="auto-join-mode"
                      value={settings.auto_join_mode}
                      onChange={(e) => void onPatch({ auto_join_mode: e.target.value })}
                      className={INPUT_CLASS}
                    >
                      {GAME_MODE_CODES.map((code, index) => (
                        <option key={code} value={code}>
                          {modes[index] ?? code}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <AutoJoinTimer
                  active={settings.auto_join_game}
                  onPatch={onPatch}
                  pushToast={pushToast}
                />
              </div>
            )}
          </div>
        </div>

        {status?.automation.running && (
          <div className="flex items-center gap-2 rounded-xl bg-brand-soft px-3 py-2 text-xs text-brand">
            <Spinner className="size-3.5" />
            <span className="truncate font-medium">{status.automation.desc ?? status.automation.task}</span>
          </div>
        )}
      </div>
    </Card>
  )
}

function ModelCard({
  status,
  settings,
  pushToast,
}: {
  status: Status | null
  settings: Settings
  pushToast: (level: string, key: string, detail?: string) => void
}) {
  const { t } = useI18n()
  const [reloading, setReloading] = useState(false)
  const bot = status?.bot
  const created = bot?.created ?? false
  const loading = bot?.loading ?? false

  const reload = async () => {
    setReloading(true)
    try {
      await api.reloadBot()
      pushToast('success', 'TOAST_MODEL_RELOADING')
    } catch (error) {
      const payload = errorToastPayload(error)
      pushToast(payload.level, payload.key, payload.detail)
    } finally {
      setReloading(false)
    }
  }

  const modes = useMemo(
    () => [
      { code: '4P', label: t('MODE_4P') },
      { code: '3P', label: t('MODE_3P') },
    ],
    [t],
  )

  const modelDetail =
    settings.model_type === 'Local'
      ? [settings.model_file, settings.model_file_3p].filter(Boolean).join(' / ')
      : settings.model_type === 'MJAPI'
        ? `${settings.mjapi_url} · ${settings.mjapi_model_select}`
        : settings.akagi_ot_url || '—'

  return (
    <Card
      title={t('MODEL_STATUS')}
      icon={<IconCpu />}
      className="xl:col-span-5"
      actions={
        <Button
          size="sm"
          variant="secondary"
          icon={<IconRefresh />}
          loading={reloading || loading}
          disabled={status?.in_game || loading}
          onClick={reload}
        >
          {t('RELOAD_MODEL')}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-3 rounded-xl border border-line bg-surface-2 p-3.5">
          <span
            className={cn(
              'size-2.5 shrink-0 rounded-full',
              created ? 'bg-ok' : loading ? 'animate-pulse bg-warn' : 'bg-danger',
            )}
          />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium text-ink">
              {created ? t('MODEL_READY') : loading ? t('MODEL_LOADING') : t('MODEL_NOT_LOADED')}
            </p>
            <p className="mt-0.5 truncate text-xs text-ink-3">
              {created && bot?.name ? bot.name : modelDetail}
            </p>
          </div>
          <Badge tone="brand">{settings.model_type}</Badge>
        </div>

        {created && bot?.info && (
          <p className="rounded-lg bg-surface-3 px-3 py-2 font-mono text-xs break-all text-ink-2">
            {bot.info}
          </p>
        )}

        <div>
          <p className="mb-1.5 text-xs font-medium text-ink-3">{t('SUPPORTED_MODES')}</p>
          <div className="flex flex-wrap gap-2">
            {modes.map((mode) => {
              const supported = bot?.supported_modes.includes(mode.code) ?? false
              return (
                <span
                  key={mode.code}
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium',
                    supported
                      ? 'border-ok/30 bg-ok-soft text-ok'
                      : 'border-line bg-surface-2 text-ink-3',
                  )}
                >
                  {supported ? <IconCheckMini /> : <IconX className="size-3" />}
                  {mode.label}
                  <span className="opacity-75">
                    {supported ? t('MODEL_SUPPORTED') : t('MODEL_UNSUPPORTED')}
                  </span>
                </span>
              )
            })}
          </div>
        </div>

        <p className="text-xs leading-relaxed text-ink-3">{t('RELOAD_MODEL_HINT')}</p>
      </div>
    </Card>
  )
}

function IconCheckMini() {
  return (
    <svg viewBox="0 0 24 24" className="size-3" fill="none" stroke="currentColor" strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m5 12.5 4.5 4.5L19 7.5" />
    </svg>
  )
}

export interface DashboardProps {
  status: Status | null
  settings: Settings
  onPatch: (patch: SettingsPatch) => Promise<boolean>
  onNavigate: (page: Page) => void
  pushToast: (level: string, key: string, detail?: string) => void
}

export function Dashboard({ status, settings, onPatch, onNavigate, pushToast }: DashboardProps) {
  const { t } = useI18n()

  const mainTone: DotTone = status?.manager_running ? 'ok' : status ? 'danger' : 'idle'
  const bridgeTone: DotTone = status?.bridge.running ? 'ok' : status ? 'danger' : 'idle'
  const browserTone: DotTone =
    status?.browser.running || status?.client_type ? 'ok' : 'idle'
  const modelTone: DotTone = status?.bot.created
    ? 'ok'
    : status?.bot.loading
      ? 'warn'
      : status
        ? 'danger'
        : 'idle'

  const clientLabel =
    status?.client_type === 'playwright'
      ? t('CLIENT_BROWSER')
      : status?.client_type === 'proxy'
        ? t('CLIENT_PROXY')
        : t('CLIENT_NONE')

  return (
    <div className="flex flex-col gap-5">
      {/* Error / warning banners */}
      {(status?.errors.main || status?.errors.game || status?.restart_required || status?.browser.zoom_off) && (
        <div className="flex flex-col gap-2.5">
          {status?.errors.main && (
            <Alert tone="danger" icon={<IconAlert />} title={t('MAIN_THREAD_ERROR')}>
              {status.errors.main.text}
              {status.errors.main.detail && (
                <span className="mt-0.5 block font-mono text-xs opacity-80">{status.errors.main.detail}</span>
              )}
            </Alert>
          )}
          {status?.errors.game && (
            <Alert tone="danger" icon={<IconAlert />} title={t('GAME_ERROR')}>
              {status.errors.game.text}
              {status.errors.game.detail && (
                <span className="mt-0.5 block font-mono text-xs opacity-80">{status.errors.game.detail}</span>
              )}
            </Alert>
          )}
          {status?.browser.zoom_off && (
            <Alert tone="warn" icon={<IconAlert />} title={t('CHECK_ZOOM')}>
              {t('BROWSER_ZOOM_OFF')}
            </Alert>
          )}
          {status?.restart_required && (
            <Alert tone="warn" icon={<IconAlert />} title={t('RESTART_REQUIRED_TITLE')}>
              {t('RESTART_REQUIRED_DESC')}
            </Alert>
          )}
        </div>
      )}

      {/* Stat tiles */}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <StatTile
          icon={<IconTerminal />}
          label={t('MAIN_THREAD')}
          value={status ? (status.manager_running ? t('ON') : t('OFF')) : t('CONNECTING')}
          sub={`${t('LOOP_LAG')} ${status?.loop_lag_ms ?? 0} ms`}
          tone={mainTone}
        />
        <StatTile
          icon={<IconShield />}
          label={t('MITM_SERVICE')}
          value={status ? (status.bridge.running ? t('ON') : t('OFF')) : t('CONNECTING')}
          sub={status?.bridge.proxy ?? `:${settings.mitm_port}`}
          tone={bridgeTone}
        />
        <StatTile
          icon={<IconGlobe />}
          label={t('BROWSER')}
          value={status ? (status.browser.running ? t('ON') : t('OFF')) : t('CONNECTING')}
          sub={clientLabel}
          tone={browserTone}
        />
        <StatTile
          icon={<IconCpu />}
          label={t('MODEL')}
          value={
            status
              ? status.bot.created
                ? (status.bot.name ?? t('MODEL_READY'))
                : status.bot.loading
                  ? t('MODEL_LOADING')
                  : t('MODEL_NOT_LOADED')
              : t('CONNECTING')
          }
          sub={settings.model_type}
          tone={modelTone}
        />
      </div>

      {/* Guidance + game info */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <GuideCard status={status} onNavigate={onNavigate} />
        <GameInfoCard status={status} />
      </div>

      {/* Controls + model */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <QuickControls status={status} settings={settings} onPatch={onPatch} pushToast={pushToast} />
        <ModelCard status={status} settings={settings} pushToast={pushToast} />
      </div>

      {/* Clock-ish footer: connection hint when still not connected */}
      {status === null && (
        <p className="flex items-center justify-center gap-2 py-2 text-xs text-ink-3">
          <IconClock className="size-3.5" /> {t('CONNECTING')}
        </p>
      )}
    </div>
  )
}
