import { createContext, useContext, useMemo, type ReactNode } from 'react'
import type { LocaleBundle } from './types'

export interface I18n {
  locale: LocaleBundle
  /** Translate a backend locale key; falls back to the key itself. */
  t: (key: string) => string
  /** Localized list (e.g. `GAME_LEVELS`). */
  list: (key: string) => string[]
  /** Localized tile / MJAI option name. */
  mjai: (code: string) => string
}

const I18nContext = createContext<I18n | null>(null)

export function createI18n(locale: LocaleBundle): I18n {
  return {
    locale,
    t: (key: string) => (key in locale.strings ? locale.strings[key] : key),
    list: (key: string) => locale.lists[key] ?? [],
    mjai: (code: string) => locale.mjai2str[code] ?? code,
  }
}

export function I18nProvider({ locale, children }: { locale: LocaleBundle; children: ReactNode }) {
  const value = useMemo(() => createI18n(locale), [locale])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useI18n(): I18n {
  const value = useContext(I18nContext)
  if (value === null) throw new Error('useI18n must be used inside <I18nProvider>')
  return value
}
