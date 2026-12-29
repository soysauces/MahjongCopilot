import { describe, expect, it } from 'vitest'
import type { Settings } from '../types'
import {
  clampNumber,
  cleanLogMessage,
  cn,
  diffSettings,
  formatBytes,
  formatCountdown,
  parseNumberInput,
} from './utils'

function makeSettings(overrides: Partial<Settings> = {}): Settings {
  return {
    language: 'ZHS',
    auto_launch_browser: false,
    update_url: 'https://update.mjcopilot.com',
    ms_url: 'https://game.maj-soul.com/1/',
    browser_width: 1280,
    browser_height: 720,
    enable_chrome_ext: false,
    mitm_port: 10999,
    upstream_proxy: '',
    enable_proxinject: false,
    inject_process_name: 'jantama_mahjongsoul',
    model_type: 'Local',
    model_file: 'mortal.pth',
    model_file_3p: 'mortal_3p.pth',
    akagi_ot_url: '',
    akagi_ot_apikey: '',
    mjapi_url: 'https://mjai.7xcnnw11phu.eu.org',
    mjapi_user: '',
    mjapi_secret: '',
    mjapi_models: [],
    mjapi_model_select: 'baseline',
    mjapi_usage: 0,
    enable_overlay: true,
    enable_automation: false,
    auto_join_game: false,
    auto_join_level: 1,
    auto_join_mode: '4E',
    auto_idle_move: false,
    auto_random_move: false,
    auto_reply_emoji_rate: 0.3,
    auto_emoji_intervel: 5,
    auto_dahai_drag: true,
    ai_randomize_choice: 1,
    delay_random_lower: 1,
    delay_random_upper: 2,
    auto_retry_interval: 1.5,
    ...overrides,
  }
}

describe('diffSettings', () => {
  it('returns an empty patch for identical settings', () => {
    const settings = makeSettings()
    expect(diffSettings(settings, { ...settings })).toEqual({})
  })

  it('returns only changed fields', () => {
    const original = makeSettings()
    const draft = makeSettings({ enable_overlay: false, mitm_port: 11000 })
    expect(diffSettings(original, draft)).toEqual({ enable_overlay: false, mitm_port: 11000 })
  })

  it('ignores read-only mjapi_usage', () => {
    const original = makeSettings()
    const draft = makeSettings({ mjapi_usage: 42 })
    expect(diffSettings(original, draft)).toEqual({})
  })

  it('compares arrays by value', () => {
    const original = makeSettings({ mjapi_models: ['a', 'b'] })
    expect(diffSettings(original, makeSettings({ mjapi_models: ['a', 'b'] }))).toEqual({})
    expect(diffSettings(original, makeSettings({ mjapi_models: ['a', 'c'] }))).toEqual({
      mjapi_models: ['a', 'c'],
    })
  })
})

describe('formatBytes', () => {
  it('formats byte sizes', () => {
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(1536)).toBe('1.5 KB')
    expect(formatBytes(10 * 1024 * 1024)).toBe('10 MB')
    expect(formatBytes(-1)).toBe('—')
  })
})

describe('formatCountdown', () => {
  it('formats seconds as HH:MM:SS', () => {
    expect(formatCountdown(0)).toBe('00:00:00')
    expect(formatCountdown(65)).toBe('00:01:05')
    expect(formatCountdown(3661)).toBe('01:01:01')
    expect(formatCountdown(-10)).toBe('00:00:00')
  })
})

describe('number helpers', () => {
  it('clamps and parses numeric inputs', () => {
    expect(clampNumber(5, 0, 3)).toBe(3)
    expect(clampNumber(Number.NaN, 1, 3)).toBe(1)
    expect(parseNumberInput('2.5', 1)).toBe(2.5)
    expect(parseNumberInput('', 1)).toBe(1)
    expect(parseNumberInput('abc', 1)).toBe(1)
  })
})

describe('cleanLogMessage', () => {
  it('strips the formatted prefix from backend log lines', () => {
    expect(cleanLogMessage('2026-01-01 12:00:00,000 INFO [MainThread] logger:12 | hello')).toBe('hello')
    expect(cleanLogMessage('plain message')).toBe('plain message')
    expect(cleanLogMessage('prefix | ')).toBe('prefix | ')
  })
})

describe('cn', () => {
  it('joins truthy strings', () => {
    expect(cn('a', false, null, undefined, 'b', 0)).toBe('a b')
  })
})
