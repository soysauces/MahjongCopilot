import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { api, wsUrl } from '../api'
import { applyEvent, INITIAL_SNAPSHOT, type LiveSnapshot } from '../lib/events'
import type { HelpState, ToastMessage, UpdateState, WSEvent } from '../types'

export type ConnectionState = 'connecting' | 'connected' | 'reconnecting' | 'offline'

type LiveAction =
  | { type: 'event'; message: WSEvent }
  | { type: 'replace-logs'; logs: LiveSnapshot['logs'] }
  | { type: 'set-update'; update: UpdateState }
  | { type: 'set-help'; help: HelpState }

function liveReducer(state: LiveSnapshot, action: LiveAction): LiveSnapshot {
  switch (action.type) {
    case 'event':
      return applyEvent(state, action.message)
    case 'replace-logs':
      return { ...state, logs: action.logs }
    case 'set-update':
      return { ...state, update: action.update }
    case 'set-help':
      return { ...state, help: action.help }
    default:
      return state
  }
}

let toastSeq = 0

export interface Live {
  state: LiveSnapshot
  connection: ConnectionState
  toasts: ToastMessage[]
  pushToast: (level: string, key: string, detail?: string) => void
  dismissToast: (id: number) => void
  setUpdate: (update: UpdateState) => void
  setHelp: (help: HelpState) => void
  reloadLogs: () => Promise<void>
}

/** Connects to `/api/ws` with exponential backoff and exposes the live backend snapshot. */
export function useLive(): Live {
  const [state, dispatch] = useReducer(liveReducer, INITIAL_SNAPSHOT)
  const [connection, setConnection] = useState<ConnectionState>('connecting')
  const [toasts, setToasts] = useState<ToastMessage[]>([])

  const pushToast = useCallback((level: string, key: string, detail = '') => {
    toastSeq += 1
    const id = toastSeq
    setToasts((prev) => [...prev.slice(-4), { id, level, key, detail }])
  }, [])

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((toast) => toast.id !== id))
  }, [])

  const toastRef = useRef(pushToast)
  useEffect(() => {
    toastRef.current = pushToast
  }, [pushToast])

  useEffect(() => {
    let disposed = false
    let socket: WebSocket | null = null
    let reconnectTimer: number | undefined
    let pingTimer: number | undefined
    let attempt = 0

    const clearPing = () => {
      if (pingTimer !== undefined) {
        window.clearInterval(pingTimer)
        pingTimer = undefined
      }
    }

    const scheduleReconnect = () => {
      if (disposed) return
      setConnection('reconnecting')
      attempt += 1
      const delay = Math.min(8000, 500 * 2 ** Math.min(attempt, 4))
      reconnectTimer = window.setTimeout(connect, delay)
    }

    const connect = () => {
      if (disposed) return
      setConnection(attempt === 0 ? 'connecting' : 'reconnecting')
      try {
        socket = new WebSocket(wsUrl())
      } catch {
        scheduleReconnect()
        return
      }
      socket.onopen = () => {
        if (disposed || socket === null) return
        attempt = 0
        setConnection('connected')
        pingTimer = window.setInterval(() => {
          if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'ping' }))
        }, 20_000)
      }
      socket.onmessage = (event: MessageEvent<string>) => {
        let message: WSEvent
        try {
          message = JSON.parse(event.data) as WSEvent
        } catch {
          return
        }
        if (message.type === 'toast') {
          toastRef.current(message.data.level, message.data.key, message.data.detail ?? '')
        } else if (message.type !== 'pong') {
          dispatch({ type: 'event', message })
        }
      }
      socket.onclose = () => {
        clearPing()
        socket = null
        scheduleReconnect()
      }
      socket.onerror = () => {
        socket?.close()
      }
    }

    connect()
    return () => {
      disposed = true
      if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer)
      clearPing()
      const open = socket
      socket = null
      open?.close()
    }
  }, [])

  const setUpdate = useCallback((update: UpdateState) => dispatch({ type: 'set-update', update }), [])
  const setHelp = useCallback((help: HelpState) => dispatch({ type: 'set-help', help }), [])

  const reloadLogs = useCallback(async () => {
    const result = await api.logs(400)
    dispatch({ type: 'replace-logs', logs: result.records })
  }, [])

  return useMemo(
    () => ({
      state,
      connection,
      toasts,
      pushToast,
      dismissToast,
      setUpdate,
      setHelp,
      reloadLogs,
    }),
    [state, connection, toasts, pushToast, dismissToast, setUpdate, setHelp, reloadLogs],
  )
}
