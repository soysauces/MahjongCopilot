/** Pure reducer for websocket events — kept free of React so it can be unit tested. */

import type { HelpState, LogEntry, Status, UpdateState, WSEvent } from '../types'

export const MAX_CLIENT_LOGS = 1000

export interface LiveSnapshot {
  status: Status | null
  update: UpdateState | null
  help: HelpState
  logs: LogEntry[]
}

export const EMPTY_HELP: HelpState = { html: null, error: null, loading: false }

export const INITIAL_SNAPSHOT: LiveSnapshot = {
  status: null,
  update: null,
  help: EMPTY_HELP,
  logs: [],
}

export function appendLog(logs: LogEntry[], entry: LogEntry): LogEntry[] {
  const next = logs.length >= MAX_CLIENT_LOGS ? logs.slice(logs.length - MAX_CLIENT_LOGS + 1) : logs.slice()
  next.push(entry)
  return next
}

/** Apply a single websocket message to the live snapshot (unknown types are ignored). */
export function applyEvent(state: LiveSnapshot, message: WSEvent): LiveSnapshot {
  switch (message.type) {
    case 'snapshot':
      return {
        status: message.data.status,
        update: message.data.update,
        help: message.data.help,
        logs: message.data.logs.slice(-MAX_CLIENT_LOGS),
      }
    case 'status':
      return { ...state, status: message.data }
    case 'update':
      return { ...state, update: message.data }
    case 'help':
      return { ...state, help: message.data }
    case 'log':
      return { ...state, logs: appendLog(state.logs, message.data) }
    default:
      return state
  }
}
