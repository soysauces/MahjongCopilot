import { ApiError } from '../api'

/** Convert any thrown value into the payload expected by `pushToast`. */
export function errorToastPayload(error: unknown): {
  level: string
  key: string
  detail: string
} {
  if (error instanceof ApiError) {
    return { level: 'error', key: error.code, detail: error.detail }
  }
  if (error instanceof Error) {
    return { level: 'error', key: '', detail: error.message }
  }
  return { level: 'error', key: '', detail: String(error) }
}
