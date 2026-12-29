import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { createI18n } from './i18n'
import type { LocaleBundle } from './types'

const srcRoot = resolve(fileURLToPath(new URL('.', import.meta.url)))
const localesDir = resolve(srcRoot, '../../backend/src/mahjong_copilot/locales')

interface RawLocale {
  code: string
  name: string
  html_lang?: string
  strings: Record<string, string>
  lists?: Record<string, string[]>
  mjai2str?: Record<string, string>
  help_sections?: { title: string; body: string }[]
}

function loadLocale(fileName: string): LocaleBundle {
  const raw = JSON.parse(readFileSync(join(localesDir, fileName), 'utf-8')) as RawLocale
  return {
    code: raw.code,
    name: raw.name,
    htmlLang: raw.html_lang ?? 'en',
    strings: raw.strings,
    lists: raw.lists ?? {},
    mjai2str: raw.mjai2str ?? {},
    helpSections: raw.help_sections ?? [],
  }
}

function listSourceFiles(dir: string, acc: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      if (entry !== 'node_modules') listSourceFiles(full, acc)
    } else if (/\.(ts|tsx)$/.test(entry) && !/\.test\.ts$/.test(entry)) {
      acc.push(full)
    }
  }
  return acc
}

const zh = loadLocale('zh-CN.json')
const en = loadLocale('en.json')

describe('createI18n', () => {
  it('translates known keys and falls back to the key itself', () => {
    const i18n = createI18n(zh)
    expect(i18n.t('SAVE')).toBe('保存')
    expect(i18n.t('NOT_A_REAL_KEY')).toBe('NOT_A_REAL_KEY')
    expect(i18n.list('GAME_LEVELS')).toHaveLength(5)
    expect(i18n.list('MISSING_LIST')).toEqual([])
    expect(i18n.mjai('1m')).toBe('一萬')
    expect(i18n.mjai('unknown')).toBe('unknown')
  })
})

describe('locale bundles', () => {
  it('zh-CN and en expose the same keys', () => {
    expect(Object.keys(en.strings).sort()).toEqual(Object.keys(zh.strings).sort())
    expect(Object.keys(en.lists).sort()).toEqual(Object.keys(zh.lists).sort())
    expect(Object.keys(en.mjai2str).sort()).toEqual(Object.keys(zh.mjai2str).sort())
  })

  it('has no empty translations', () => {
    for (const bundle of [zh, en]) {
      const empty = Object.entries(bundle.strings)
        .filter(([, value]) => value.trim() === '')
        .map(([key]) => key)
      expect(empty, `empty strings in ${bundle.code}`).toEqual([])
      expect(bundle.helpSections.length).toBeGreaterThan(0)
    }
  })

  it('every literal translation key used in the UI exists in both locales', () => {
    const missing: string[] = []
    for (const file of listSourceFiles(srcRoot)) {
      const source = readFileSync(file, 'utf-8')
      const keys = new Set<string>()
      for (const match of source.matchAll(/\bt\('([A-Z][A-Z0-9_]+)'\)/g)) keys.add(match[1])
      for (const match of source.matchAll(/'((?:TOAST|ERR)_[A-Z0-9_]+)'/g)) keys.add(match[1])
      for (const key of keys) {
        if (!(key in zh.strings) || !(key in en.strings)) missing.push(`${key} (${file.slice(srcRoot.length + 1)})`)
      }
    }
    expect(missing).toEqual([])
  })
})
