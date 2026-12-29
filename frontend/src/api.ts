import type {
  HelpState,
  LogEntry,
  Meta,
  ModelsResult,
  Settings,
  SettingsPatch,
  SettingsResult,
  Status,
  UpdateState,
} from './types'

/** Error raised for any non-2xx API response, mirroring the backend error envelope. */
export class ApiError extends Error {
  readonly code: string
  readonly detail: string
  readonly status: number

  constructor(code: string, detail: string, status: number) {
    super(detail || code)
    this.name = 'ApiError'
    this.code = code
    this.detail = detail
    this.status = status
  }
}

interface ErrorEnvelope {
  error?: { code?: string; detail?: string }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (cause) {
    throw new ApiError('ERR_BACKEND_UNREACHABLE', String(cause), 0)
  }
  if (!response.ok) {
    let code = 'ERR_UNKNOWN'
    let detail = response.statusText
    try {
      const data = (await response.json()) as ErrorEnvelope
      code = data.error?.code ?? code
      detail = data.error?.detail ?? detail
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(code, detail, response.status)
  }
  return (await response.json()) as T
}

export const api = {
  meta: () => request<Meta>('GET', '/api/meta'),
  settings: () => request<Settings>('GET', '/api/settings'),
  patchSettings: (patch: SettingsPatch) => request<SettingsResult>('PATCH', '/api/settings', patch),
  resetSettings: () => request<SettingsResult>('POST', '/api/settings/reset', {}),
  status: () => request<Status>('GET', '/api/status'),
  startBrowser: () => request<{ starting: boolean }>('POST', '/api/browser/start', {}),
  stopBrowser: () => request<{ stopped: boolean }>('POST', '/api/browser/stop', {}),
  reloadBot: () => request<Status>('POST', '/api/bot/reload', {}),
  logs: (limit = 200) => request<{ records: LogEntry[] }>('GET', `/api/logs?limit=${limit}`),
  models: () => request<ModelsResult>('GET', '/api/models'),
  open: (target: 'models' | 'logs' | 'logfile' | 'data') =>
    request<{ opened: boolean; path: string }>('POST', `/api/open/${target}`, {}),
  update: () => request<UpdateState>('GET', '/api/update'),
  updateCheck: () => request<UpdateState>('POST', '/api/update/check', {}),
  updateDownload: () => request<UpdateState>('POST', '/api/update/download', {}),
  updateInstall: () => request<{ installing: boolean }>('POST', '/api/update/install', {}),
  help: () => request<HelpState>('GET', '/api/help'),
  helpRefresh: () => request<HelpState>('POST', '/api/help/refresh', {}),
  exit: () => request<{ exiting: boolean }>('POST', '/api/app/exit', {}),
}

export function wsUrl(location: Pick<Location, 'protocol' | 'host'> = window.location): string {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${location.host}/api/ws`
}
