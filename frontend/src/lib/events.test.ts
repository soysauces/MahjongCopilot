import { describe, expect, it } from 'vitest'
import type { HelpState, LogEntry, Status, UpdateState, WSEvent } from '../types'
import {
  appendLog,
  applyEvent,
  EMPTY_HELP,
  INITIAL_SNAPSHOT,
  MAX_CLIENT_LOGS,
  type LiveSnapshot,
} from './events'

const status = {
  version: '1.0.0',
  manager_running: true,
  loop_lag_ms: 0,
  in_game: false,
  game_syncing: false,
  bot_calculating: false,
  bot: { created: true, loading: false, name: 'Mortal', info: null, supported_modes: ['4P'] },
  client_type: null,
  browser: {
    running: false,
    page_normal: false,
    overlay_working: false,
    zoom_off: false,
    title: null,
    last_error: null,
  },
  bridge: { running: true, proxy: 'http://127.0.0.1:10999', port: 10999, cert_file: 'ca.cer' },
  proxy_inject_running: false,
  ui_state: 'not_running',
  automation: { running: false, task: null, desc: null },
  game_info: null,
  guide: null,
  status: { level: 'ready' as const, text: 'Ready' },
  errors: { main: null, game: null },
  restart_required: false,
} satisfies Status

const update: UpdateState = {
  phase: 'idle',
  current_version: '1.0.0',
  latest_version: null,
  progress: '',
  percent: 0,
  error: '',
  supported: true,
  can_download: false,
  can_install: false,
}

function logEntry(index: number): LogEntry {
  return { time: '12:00:00', timestamp: index, level: 'INFO', name: 'mc', message: `line ${index}` }
}

describe('applyEvent', () => {
  it('applies a snapshot payload', () => {
    const message: WSEvent = {
      type: 'snapshot',
      data: { status, update, help: { html: '<h1>Help</h1>', error: null, loading: false }, logs: [logEntry(1)] },
    }
    const next = applyEvent(INITIAL_SNAPSHOT, message)
    expect(next.status).toBe(status)
    expect(next.update).toBe(update)
    expect(next.help.html).toBe('<h1>Help</h1>')
    expect(next.logs).toHaveLength(1)
  })

  it('updates status without touching logs', () => {
    const base: LiveSnapshot = { ...INITIAL_SNAPSHOT, status, logs: [logEntry(1)] }
    const nextStatus = { ...status, loop_lag_ms: 12 }
    const next = applyEvent(base, { type: 'status', data: nextStatus })
    expect(next.status?.loop_lag_ms).toBe(12)
    expect(next.logs).toBe(base.logs)
  })

  it('updates help and update state', () => {
    const help: HelpState = { html: null, error: 'boom', loading: false }
    const withHelp = applyEvent(INITIAL_SNAPSHOT, { type: 'help', data: help })
    expect(withHelp.help).toEqual(help)
    const nextUpdate: UpdateState = { ...update, phase: 'available', latest_version: '2.0.0' }
    const withUpdate = applyEvent(withHelp, { type: 'update', data: nextUpdate })
    expect(withUpdate.update).toEqual(nextUpdate)
    expect(withUpdate.help).toEqual(help)
  })

  it('appends log entries and ignores non-state events', () => {
    const first = applyEvent(INITIAL_SNAPSHOT, { type: 'log', data: logEntry(1) })
    const second = applyEvent(first, { type: 'log', data: logEntry(2) })
    expect(second.logs.map((entry) => entry.message)).toEqual(['line 1', 'line 2'])
    const pong = applyEvent(second, { type: 'pong', data: { time: 1 } })
    expect(pong).toBe(second)
  })

  it('keeps the help default untouched initially', () => {
    expect(INITIAL_SNAPSHOT.help).toBe(EMPTY_HELP)
    expect(INITIAL_SNAPSHOT.status).toBeNull()
  })
})

describe('appendLog', () => {
  it('caps the client-side log buffer', () => {
    let logs: LogEntry[] = []
    for (let i = 0; i < MAX_CLIENT_LOGS + 25; i += 1) {
      logs = appendLog(logs, logEntry(i))
    }
    expect(logs).toHaveLength(MAX_CLIENT_LOGS)
    expect(logs[0].message).toBe('line 25')
    expect(logs[logs.length - 1].message).toBe(`line ${MAX_CLIENT_LOGS + 24}`)
  })
})
