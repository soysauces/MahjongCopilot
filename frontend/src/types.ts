/** Shared JSON contract between the FastAPI backend and this UI. */

export type StatusLevel = 'ok' | 'error' | 'warn' | 'ready' | 'idle'

export interface LocaleBundle {
  code: string
  name: string
  htmlLang: string
  strings: Record<string, string>
  lists: Record<string, string[]>
  mjai2str: Record<string, string>
  helpSections: { title: string; body: string }[]
}

export interface Meta {
  version: string
  platform: string
  website: string
  dataDir: string
  modelsDir: string
  logsDir: string
  logFile: string | null
  locales: LocaleBundle[]
  locale: LocaleBundle
  modelTypes: string[]
  gameModes: string[]
  updateSupported: boolean
  exitSupported: boolean
}

export interface Settings {
  language: string
  auto_launch_browser: boolean
  update_url: string
  ms_url: string
  browser_width: number
  browser_height: number
  enable_chrome_ext: boolean
  mitm_port: number
  upstream_proxy: string
  enable_proxinject: boolean
  inject_process_name: string
  model_type: string
  model_file: string
  model_file_3p: string
  akagi_ot_url: string
  akagi_ot_apikey: string
  mjapi_url: string
  mjapi_user: string
  mjapi_secret: string
  mjapi_models: string[]
  mjapi_model_select: string
  mjapi_usage: number
  enable_overlay: boolean
  enable_automation: boolean
  auto_join_game: boolean
  auto_join_level: number
  auto_join_mode: string
  auto_idle_move: boolean
  auto_random_move: boolean
  auto_reply_emoji_rate: number
  auto_emoji_intervel: number
  auto_dahai_drag: boolean
  ai_randomize_choice: number
  delay_random_lower: number
  delay_random_upper: number
  auto_retry_interval: number
}

export type SettingsPatch = Partial<Settings>

export interface SettingsResult {
  settings: Settings
  restartRequired: boolean
  botReloadRequired: boolean
}

export interface GuideOption {
  label: string
  probability: number
}

export interface Guide {
  action_type: string
  text: string
  options: GuideOption[]
  pai: string | null
  tsumogiri: boolean | null
}

export interface GameInfo {
  bakaze: string | null
  jikaze: string | null
  kyoku: number | null
  honba: number | null
  kyotaku: number
  my_tehai: string[]
  my_tsumohai: string | null
  self_reached: boolean
  self_seat: number
  player_reached: boolean[]
  is_first_round: boolean
  scores: number[]
  dora_markers: string[]
  mode: string | null
}

export interface ErrorInfo {
  key: string
  detail: string
  text: string
}

export interface Status {
  version: string
  manager_running: boolean
  loop_lag_ms: number
  in_game: boolean
  game_syncing: boolean
  bot_calculating: boolean
  bot: {
    created: boolean
    loading: boolean
    name: string | null
    info: string | null
    supported_modes: string[]
  }
  client_type: 'playwright' | 'proxy' | null
  browser: {
    running: boolean
    page_normal: boolean
    overlay_working: boolean
    zoom_off: boolean
    title: string | null
    last_error: string | null
  }
  bridge: {
    running: boolean
    proxy: string | null
    port: number
    cert_file: string
  }
  proxy_inject_running: boolean
  ui_state: string
  automation: {
    running: boolean
    task: string | null
    desc: string | null
  }
  game_info: GameInfo | null
  guide: Guide | null
  status: { level: StatusLevel; text: string }
  errors: { main: ErrorInfo | null; game: ErrorInfo | null }
  restart_required: boolean
}

export type UpdatePhase =
  | 'idle'
  | 'checking'
  | 'up_to_date'
  | 'available'
  | 'downloading'
  | 'unzipping'
  | 'prepared'
  | 'error'

export interface UpdateState {
  phase: UpdatePhase
  current_version: string
  latest_version: string | null
  progress: string
  percent: number
  error: string
  supported: boolean
  can_download: boolean
  can_install: boolean
}

export interface HelpState {
  html: string | null
  error: string | null
  loading: boolean
}

export interface LogEntry {
  time: string
  timestamp: number
  level: string
  name: string
  message: string
}

export interface ModelFile {
  name: string
  size: number
  modified: number
}

export interface ModelsResult {
  dir: string
  files: ModelFile[]
}

export interface ToastMessage {
  id: number
  level: string
  key: string
  detail: string
}

export interface ToastEvent {
  level: string
  key: string
  detail: string
}

export type WSEvent =
  | {
      type: 'snapshot'
      data: { status: Status; update: UpdateState; help: HelpState; logs: LogEntry[] }
    }
  | { type: 'status'; data: Status }
  | { type: 'update'; data: UpdateState }
  | { type: 'help'; data: HelpState }
  | { type: 'log'; data: LogEntry }
  | { type: 'toast'; data: ToastEvent }
  | { type: 'pong'; data: { time: number } }
