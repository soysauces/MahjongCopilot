import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { ConfirmDialog } from '../components/ConfirmDialog'
import {
  IconAlert,
  IconCheck,
  IconCpu,
  IconDownload,
  IconFolder,
  IconGlobe,
  IconLoader,
  IconRefresh,
  IconSettings,
  IconShield,
  IconZap,
} from '../components/icons'
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  INPUT_CLASS,
  NumberInput,
  ProgressBar,
  Toggle,
} from '../components/ui'
import { useI18n } from '../i18n'
import { errorToastPayload } from '../lib/errors'
import { diffSettings } from '../lib/utils'
import type { Meta, ModelFile, Settings as SettingsModel, SettingsResult, UpdateState } from '../types'

const RANDOM_CHOICE_OPTIONS = [0, 1, 2, 3, 4, 5]

function ToggleRow({
  label,
  hint,
  checked,
  onChange,
  disabled,
}: {
  label: string
  hint?: string
  checked: boolean
  onChange: (next: boolean) => void
  disabled?: boolean
}) {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-line bg-surface-2 px-3.5 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-[13px] font-medium text-ink">{label}</p>
        {hint && <p className="mt-0.5 text-xs leading-relaxed text-ink-3">{hint}</p>}
      </div>
      <Toggle checked={checked} onChange={onChange} disabled={disabled} label={label} />
    </div>
  )
}

function UpdatePhaseView({ update }: { update: UpdateState | null }) {
  const { t } = useI18n()
  const phase = update?.phase ?? 'idle'

  switch (phase) {
    case 'checking':
      return (
        <p className="flex items-center gap-2 text-sm text-info">
          <IconLoader className="size-4 animate-spin" /> {t('CHECKING_UPDATE')}
        </p>
      )
    case 'up_to_date':
      return (
        <p className="flex items-center gap-2 text-sm text-ok">
          <IconCheck className="size-4" /> {t('NO_UPDATE_FOUND')}
        </p>
      )
    case 'available':
      return (
        <div className="flex flex-col gap-1">
          <p className="text-sm font-medium text-info">{t('UPDATE_AVAILABLE')}</p>
          <p className="text-sm text-ink-2">
            {t('LATEST_VERSION')}: <span className="font-semibold text-ink">{update?.latest_version}</span>
          </p>
        </div>
      )
    case 'downloading':
      return (
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between text-sm">
            <span className="flex items-center gap-2 text-info">
              <IconLoader className="size-4 animate-spin" /> {t('DOWNLOADING')}
            </span>
            <span className="font-mono text-xs text-ink-2">{update?.progress}</span>
          </div>
          <ProgressBar percent={update?.percent ?? 0} />
        </div>
      )
    case 'unzipping':
      return (
        <p className="flex items-center gap-2 text-sm text-info">
          <IconLoader className="size-4 animate-spin" /> {t('UNZIPPING')}
        </p>
      )
    case 'prepared':
      return (
        <div className="flex flex-col gap-1">
          <p className="flex items-center gap-2 text-sm font-medium text-ok">
            <IconCheck className="size-4" /> {t('UPDATE_PREPARED')}
          </p>
          <p className="text-xs text-ink-3">{t('UPDATE_RESTART_NOTE')}</p>
        </div>
      )
    case 'error':
      return (
        <Alert tone="danger" icon={<IconAlert />} title={t('UPDATE_ERROR')}>
          {update?.error || '—'}
        </Alert>
      )
    default:
      return <p className="text-sm text-ink-3">{t('UPDATE_IDLE')}</p>
  }
}

export interface SettingsProps {
  meta: Meta
  settings: SettingsModel
  update: UpdateState | null
  onSaved: (result: SettingsResult) => void | Promise<void>
  onUpdateState: (update: UpdateState) => void
  pushToast: (level: string, key: string, detail?: string) => void
}

export function Settings({
  meta,
  settings,
  update,
  onSaved,
  onUpdateState,
  pushToast,
}: SettingsProps) {
  const { t } = useI18n()
  const [draft, setDraft] = useState<SettingsModel>(settings)
  const [prevSettings, setPrevSettings] = useState(settings)
  const [saving, setSaving] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [confirmReset, setConfirmReset] = useState(false)
  const [restartNotice, setRestartNotice] = useState(false)
  const [models, setModels] = useState<ModelFile[]>([])
  const [updateBusy, setUpdateBusy] = useState(false)

  // Reset the draft when the persisted settings change (save / reset / external update).
  if (prevSettings !== settings) {
    setPrevSettings(settings)
    setDraft(settings)
  }

  const loadModels = useCallback(async () => {
    try {
      const result = await api.models()
      setModels(result.files)
    } catch {
      setModels([])
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    api
      .models()
      .then((result) => {
        if (!cancelled) setModels(result.files)
      })
      .catch(() => {
        if (!cancelled) setModels([])
      })
    return () => {
      cancelled = true
    }
  }, [])

  const patch = useMemo(() => diffSettings(settings, draft), [settings, draft])
  const dirty = Object.keys(patch).length > 0

  const set = <K extends keyof SettingsModel>(key: K, value: SettingsModel[K]) => {
    setDraft((previous) => ({ ...previous, [key]: value }))
  }

  const toastError = (error: unknown) => {
    const payload = errorToastPayload(error)
    pushToast(payload.level, payload.key, payload.detail)
  }

  const save = async () => {
    if (!dirty || saving) return
    setSaving(true)
    try {
      const result = await api.patchSettings(patch)
      setRestartNotice(result.restartRequired)
      await onSaved(result)
      pushToast('success', 'TOAST_SETTINGS_SAVED')
    } catch (error) {
      toastError(error)
    } finally {
      setSaving(false)
    }
  }

  const reset = async () => {
    setResetting(true)
    try {
      const result = await api.resetSettings()
      setRestartNotice(result.restartRequired)
      await onSaved(result)
      setConfirmReset(false)
      pushToast('success', 'TOAST_SETTINGS_SAVED')
    } catch (error) {
      toastError(error)
    } finally {
      setResetting(false)
    }
  }

  const updateAction = async (action: () => Promise<UpdateState>) => {
    setUpdateBusy(true)
    try {
      onUpdateState(await action())
    } catch (error) {
      toastError(error)
    } finally {
      setUpdateBusy(false)
    }
  }

  const installUpdate = async () => {
    setUpdateBusy(true)
    try {
      await api.updateInstall()
    } catch (error) {
      toastError(error)
    } finally {
      setUpdateBusy(false)
    }
  }

  const openFolder = async (target: 'models' | 'logs' | 'data') => {
    try {
      await api.open(target)
    } catch (error) {
      toastError(error)
    }
  }

  const modelFileOptions = (current: string): string[] => {
    const names = models.map((file) => file.name)
    if (current && !names.includes(current)) names.unshift(current)
    return names
  }

  const phase = update?.phase ?? 'idle'
  const updateBusyPhase = phase === 'checking' || phase === 'downloading' || phase === 'unzipping'
  const localeName = meta.locale.name

  return (
    <div className="flex flex-col gap-5 pb-4">
      {restartNotice && (
        <Alert tone="warn" icon={<IconAlert />} title={t('RESTART_REQUIRED_TITLE')}>
          {t('RESTART_REQUIRED_DESC')}
        </Alert>
      )}

      {/* General */}
      <Card title={t('SETTINGS_GENERAL')} icon={<IconSettings />}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('LANGUAGE')} htmlFor="s-language" hint={localeName}>
            <select
              id="s-language"
              value={draft.language}
              onChange={(e) => set('language', e.target.value)}
              className={INPUT_CLASS}
            >
              {meta.locales.map((locale) => (
                <option key={locale.code} value={locale.code}>
                  {locale.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t('UPDATE')} htmlFor="s-update-url">
            <input
              id="s-update-url"
              type="url"
              value={draft.update_url}
              onChange={(e) => set('update_url', e.target.value)}
              className={INPUT_CLASS}
              spellCheck={false}
            />
          </Field>
        </div>
      </Card>

      {/* Browser */}
      <Card title={t('SETTINGS_BROWSER')} icon={<IconGlobe />}>
        <div className="grid gap-4 sm:grid-cols-2">
          <ToggleRow
            label={t('AUTO_LAUNCH_BROWSER')}
            hint={t('AUTO_LAUNCH_BROWSER_HINT')}
            checked={draft.auto_launch_browser}
            onChange={(next) => set('auto_launch_browser', next)}
          />
          <ToggleRow
            label={t('ENABLE_CHROME_EXT')}
            hint={t('ENABLE_CHROME_EXT_HINT')}
            checked={draft.enable_chrome_ext}
            onChange={(next) => set('enable_chrome_ext', next)}
          />
          <Field label={t('MAJSOUL_URL')} htmlFor="s-ms-url" className="sm:col-span-2">
            <input
              id="s-ms-url"
              type="url"
              value={draft.ms_url}
              onChange={(e) => set('ms_url', e.target.value)}
              className={INPUT_CLASS}
              spellCheck={false}
            />
          </Field>
          <Field label={`${t('CLIENT_SIZE')} · W`} htmlFor="s-bw">
            <NumberInput
              id="s-bw"
              value={draft.browser_width}
              min={1}
              max={19999}
              step={1}
              onChange={(next) => set('browser_width', Math.round(next))}
            />
          </Field>
          <Field label={`${t('CLIENT_SIZE')} · H`} htmlFor="s-bh">
            <NumberInput
              id="s-bh"
              value={draft.browser_height}
              min={1}
              max={19999}
              step={1}
              onChange={(next) => set('browser_height', Math.round(next))}
            />
          </Field>
        </div>
      </Card>

      {/* Proxy */}
      <Card title={t('SETTINGS_PROXY')} icon={<IconShield />}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('MITM_PORT')} htmlFor="s-port" hint={t('MITM_PORT_ERROR_PROMPT')}>
            <NumberInput
              id="s-port"
              value={draft.mitm_port}
              min={1000}
              max={65535}
              step={1}
              onChange={(next) => set('mitm_port', Math.round(next))}
            />
          </Field>
          <Field label={t('UPSTREAM_PROXY')} htmlFor="s-proxy" hint={t('UPSTREAM_PROXY_HINT')}>
            <input
              id="s-proxy"
              type="text"
              value={draft.upstream_proxy}
              onChange={(e) => set('upstream_proxy', e.target.value.trim())}
              placeholder="http://127.0.0.1:7890"
              className={INPUT_CLASS}
              spellCheck={false}
            />
          </Field>
          <ToggleRow
            label={t('CLIENT_INJECT_PROXY')}
            hint={t('CLIENT_INJECT_PROXY_HINT')}
            checked={draft.enable_proxinject}
            onChange={(next) => set('enable_proxinject', next)}
          />
          <Field label={t('INJECT_PROCESS_NAME')} htmlFor="s-inject">
            <input
              id="s-inject"
              type="text"
              value={draft.inject_process_name}
              onChange={(e) => set('inject_process_name', e.target.value)}
              className={INPUT_CLASS}
              spellCheck={false}
            />
          </Field>
        </div>
      </Card>

      {/* Model */}
      <Card
        title={t('SETTINGS_MODEL')}
        icon={<IconCpu />}
        actions={
          <Button size="sm" variant="secondary" icon={<IconRefresh />} onClick={() => void loadModels()}>
            {t('REFRESH')}
          </Button>
        }
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('MODEL_TYPE')} htmlFor="s-model-type">
            <select
              id="s-model-type"
              value={draft.model_type}
              onChange={(e) => set('model_type', e.target.value)}
              className={INPUT_CLASS}
            >
              {meta.modelTypes.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>
          </Field>

          {draft.model_type === 'Local' && (
            <>
              <div className="hidden sm:block" />
              <Field label={t('AI_MODEL_FILE')} htmlFor="s-model-file" hint={t('MODEL_FILE_HINT')}>
                <select
                  id="s-model-file"
                  value={draft.model_file}
                  onChange={(e) => set('model_file', e.target.value)}
                  className={INPUT_CLASS}
                >
                  <option value="">{t('NONE')}</option>
                  {modelFileOptions(draft.model_file).map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t('AI_MODEL_FILE_3P')} htmlFor="s-model-file-3p">
                <select
                  id="s-model-file-3p"
                  value={draft.model_file_3p}
                  onChange={(e) => set('model_file_3p', e.target.value)}
                  className={INPUT_CLASS}
                >
                  <option value="">{t('NONE')}</option>
                  {modelFileOptions(draft.model_file_3p).map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </Field>
              <div className="sm:col-span-2">
                <Button size="sm" variant="secondary" icon={<IconFolder />} onClick={() => void openFolder('models')}>
                  {t('MODELS_FOLDER')}
                </Button>
              </div>
            </>
          )}

          {draft.model_type === 'AkagiOT' && (
            <>
              <Field label={t('AKAGI_OT_URL')} htmlFor="s-akagi-url">
                <input
                  id="s-akagi-url"
                  type="text"
                  value={draft.akagi_ot_url}
                  onChange={(e) => set('akagi_ot_url', e.target.value.trim())}
                  className={INPUT_CLASS}
                  spellCheck={false}
                />
              </Field>
              <Field label={t('AKAGI_OT_APIKEY')} htmlFor="s-akagi-key">
                <input
                  id="s-akagi-key"
                  type="password"
                  value={draft.akagi_ot_apikey}
                  onChange={(e) => set('akagi_ot_apikey', e.target.value)}
                  className={INPUT_CLASS}
                  autoComplete="off"
                />
              </Field>
            </>
          )}

          {draft.model_type === 'MJAPI' && (
            <>
              <Field label={t('MJAPI_URL')} htmlFor="s-mjapi-url">
                <input
                  id="s-mjapi-url"
                  type="url"
                  value={draft.mjapi_url}
                  onChange={(e) => set('mjapi_url', e.target.value.trim())}
                  className={INPUT_CLASS}
                  spellCheck={false}
                />
              </Field>
              <Field label={t('MJAPI_USER')} htmlFor="s-mjapi-user">
                <input
                  id="s-mjapi-user"
                  type="text"
                  value={draft.mjapi_user}
                  onChange={(e) => set('mjapi_user', e.target.value)}
                  className={INPUT_CLASS}
                  autoComplete="off"
                />
              </Field>
              <Field label={t('MJAPI_SECRET')} htmlFor="s-mjapi-secret">
                <input
                  id="s-mjapi-secret"
                  type="password"
                  value={draft.mjapi_secret}
                  onChange={(e) => set('mjapi_secret', e.target.value)}
                  className={INPUT_CLASS}
                  autoComplete="off"
                />
              </Field>
              <Field
                label={t('MJAPI_MODEL_SELECT')}
                htmlFor="s-mjapi-model"
                hint={draft.mjapi_models.length === 0 ? t('LOGIN_TO_REFRESH') : undefined}
              >
                {draft.mjapi_models.length > 0 ? (
                  <select
                    id="s-mjapi-model"
                    value={draft.mjapi_model_select}
                    onChange={(e) => set('mjapi_model_select', e.target.value)}
                    className={INPUT_CLASS}
                  >
                    {Array.from(new Set([draft.mjapi_model_select, ...draft.mjapi_models]))
                      .filter(Boolean)
                      .map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                  </select>
                ) : (
                  <input
                    id="s-mjapi-model"
                    type="text"
                    value={draft.mjapi_model_select}
                    onChange={(e) => set('mjapi_model_select', e.target.value)}
                    className={INPUT_CLASS}
                  />
                )}
              </Field>
              <Field label={t('MJAPI_USAGE')}>
                <div className="flex h-10 items-center gap-2 rounded-xl border border-line bg-surface-2 px-3 text-sm text-ink-2">
                  <Badge tone="info">{draft.mjapi_usage}</Badge>
                </div>
              </Field>
            </>
          )}
          <p className="text-xs leading-relaxed text-ink-3 sm:col-span-2">{t('SETTINGS_TIPS')}</p>
        </div>
      </Card>

      {/* Autoplay */}
      <Card title={t('SETTINGS_AUTOPLAY')} icon={<IconZap />}>
        <div className="grid gap-4 sm:grid-cols-2">
          <ToggleRow
            label={t('AUTO_IDLE_MOVE')}
            checked={draft.auto_idle_move}
            onChange={(next) => set('auto_idle_move', next)}
          />
          <ToggleRow
            label={t('MOUSE_RANDOM_MOVE')}
            checked={draft.auto_random_move}
            onChange={(next) => set('auto_random_move', next)}
          />
          <ToggleRow
            label={t('DRAG_DAHAI')}
            checked={draft.auto_dahai_drag}
            onChange={(next) => set('auto_dahai_drag', next)}
          />
          <Field label={t('RANDOM_CHOICE')} htmlFor="s-random-choice">
            <select
              id="s-random-choice"
              value={draft.ai_randomize_choice}
              onChange={(e) => set('ai_randomize_choice', Number(e.target.value))}
              className={INPUT_CLASS}
            >
              {RANDOM_CHOICE_OPTIONS.map((value) => (
                <option key={value} value={value}>
                  {value === 0 ? t('RANDOM_CHOICE_OFF') : String(value)}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t('REPLY_EMOJI_CHANCE')} htmlFor="s-emoji-rate">
            <NumberInput
              id="s-emoji-rate"
              value={draft.auto_reply_emoji_rate}
              min={0}
              max={1}
              step={0.05}
              onChange={(next) => set('auto_reply_emoji_rate', next)}
            />
          </Field>
          <Field label={t('EMOJI_INTERVAL')} htmlFor="s-emoji-interval">
            <NumberInput
              id="s-emoji-interval"
              value={draft.auto_emoji_intervel}
              min={1.01}
              max={29.9}
              step={0.5}
              onChange={(next) => set('auto_emoji_intervel', next)}
            />
          </Field>
          <Field label={t('DELAY_LOWER')} htmlFor="s-delay-lower">
            <NumberInput
              id="s-delay-lower"
              value={draft.delay_random_lower}
              min={0}
              max={120}
              step={0.1}
              onChange={(next) => set('delay_random_lower', next)}
            />
          </Field>
          <Field label={t('DELAY_UPPER')} htmlFor="s-delay-upper">
            <NumberInput
              id="s-delay-upper"
              value={draft.delay_random_upper}
              min={0}
              max={120}
              step={0.1}
              onChange={(next) => set('delay_random_upper', next)}
            />
          </Field>
          <Field label={t('RETRY_INTERVAL')} htmlFor="s-retry">
            <NumberInput
              id="s-retry"
              value={draft.auto_retry_interval}
              min={0.51}
              max={29.9}
              step={0.1}
              onChange={(next) => set('auto_retry_interval', next)}
            />
          </Field>
        </div>
      </Card>

      {/* Update */}
      <Card title={t('UPDATE')} icon={<IconDownload />}>
        <div className="flex flex-col gap-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-line bg-surface-2 px-3.5 py-3">
              <p className="text-xs text-ink-3">{t('CURRENT_VERSION')}</p>
              <p className="mt-0.5 font-mono text-sm font-semibold text-ink">
                v{update?.current_version ?? meta.version}
              </p>
            </div>
            <div className="rounded-xl border border-line bg-surface-2 px-3.5 py-3">
              <p className="text-xs text-ink-3">{t('LATEST_VERSION')}</p>
              <p className="mt-0.5 font-mono text-sm font-semibold text-ink">
                {update?.latest_version ? `v${update.latest_version}` : t('NO_UPDATE')}
              </p>
            </div>
          </div>

          <UpdatePhaseView update={update} />

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              icon={<IconRefresh />}
              loading={phase === 'checking' || updateBusy}
              disabled={updateBusyPhase}
              onClick={() => void updateAction(api.updateCheck)}
            >
              {t('CHECK_FOR_UPDATE')}
            </Button>
            {update?.can_download && (
              <Button
                variant="primary"
                icon={<IconDownload />}
                disabled={updateBusy}
                onClick={() => void updateAction(api.updateDownload)}
              >
                {t('DOWNLOAD_UPDATE')}
              </Button>
            )}
            {update?.can_install && (
              <Button
                variant="primary"
                icon={<IconCheck />}
                loading={updateBusy}
                onClick={() => void installUpdate()}
              >
                {t('START_UPDATE')}
              </Button>
            )}
          </div>
        </div>
      </Card>

      {/* Folders & reset */}
      <Card title={t('FOLDERS')} icon={<IconFolder />}>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" icon={<IconFolder />} onClick={() => void openFolder('models')}>
            {t('OPEN_MODELS_DIR')}
          </Button>
          <Button size="sm" variant="secondary" icon={<IconFolder />} onClick={() => void openFolder('logs')}>
            {t('OPEN_LOGS_DIR')}
          </Button>
          <Button size="sm" variant="secondary" icon={<IconFolder />} onClick={() => void openFolder('data')}>
            {t('OPEN_DATA_DIR')}
          </Button>
          <Button
            size="sm"
            variant="danger"
            icon={<IconRefresh />}
            className="ml-auto"
            onClick={() => setConfirmReset(true)}
          >
            {t('RESET_DEFAULTS')}
          </Button>
        </div>
      </Card>

      {/* Sticky save bar */}
      <div className="sticky bottom-4 z-20 flex flex-col gap-3 rounded-2xl border border-line bg-surface/95 px-4 py-3 shadow-lg backdrop-blur sm:flex-row sm:items-center">
        <p className="min-w-0 flex-1 text-xs leading-relaxed text-ink-3">
          {dirty ? t('SETTINGS_TIPS') : t('SETTINGS_SAVED')}
        </p>
        <div className="flex shrink-0 justify-end gap-2">
          <Button
            variant="ghost"
            size="sm"
            disabled={!dirty || saving}
            onClick={() => setDraft(settings)}
          >
            {t('CANCEL')}
          </Button>
          <Button variant="primary" size="sm" loading={saving} disabled={!dirty || saving} onClick={() => void save()}>
            {t('SAVE')}
          </Button>
        </div>
      </div>

      <ConfirmDialog
        open={confirmReset}
        title={t('RESET_DEFAULTS')}
        message={t('RESET_DEFAULTS_CONFIRM')}
        confirmLabel={t('RESET_DEFAULTS')}
        busy={resetting}
        onConfirm={() => void reset()}
        onCancel={() => setConfirmReset(false)}
      />
    </div>
  )
}
