import { useState } from 'react'
import { api } from '../api'
import {
  IconAlert,
  IconBook,
  IconExternal,
  IconGlobe,
  IconLoader,
  IconRefresh,
} from '../components/icons'
import { Alert, Badge, Button, Card, EmptyState } from '../components/ui'
import { useI18n } from '../i18n'
import { errorToastPayload } from '../lib/errors'
import type { HelpState, Meta } from '../types'

export function Help({
  meta,
  help,
  onHelp,
  pushToast,
}: {
  meta: Meta
  help: HelpState
  onHelp: (help: HelpState) => void
  pushToast: (level: string, key: string, detail?: string) => void
}) {
  const { t, locale } = useI18n()
  const [refreshing, setRefreshing] = useState(false)

  const refresh = async () => {
    setRefreshing(true)
    try {
      const state = await api.helpRefresh()
      onHelp(state)
    } catch (error) {
      const payload = errorToastPayload(error)
      pushToast(payload.level, payload.key, payload.detail)
    } finally {
      setRefreshing(false)
    }
  }

  const openWebsite = () => {
    window.open(meta.website, '_blank', 'noopener,noreferrer')
  }

  const sections = locale.helpSections

  return (
    <div className="flex flex-col gap-5">
      {sections.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2">
          {sections.map((section, index) => (
            <section
              key={`${section.title}-${index}`}
              className="mc-card rounded-2xl border border-line bg-surface p-5"
            >
              <div className="mb-2.5 flex items-center gap-2.5">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand-soft font-mono text-xs font-bold text-brand">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <h3 className="text-sm font-semibold text-ink">{section.title}</h3>
              </div>
              <p className="text-sm leading-relaxed whitespace-pre-line text-ink-2">{section.body}</p>
            </section>
          ))}
        </div>
      )}

      <Card
        title={t('HELP')}
        subtitle={meta.website}
        icon={<IconBook />}
        actions={
          <>
            <Button size="sm" variant="secondary" icon={<IconExternal />} onClick={openWebsite}>
              {t('OPEN_WEBSITE')}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              icon={<IconRefresh />}
              loading={refreshing || help.loading}
              onClick={() => void refresh()}
            >
              {t('REFRESH')}
            </Button>
          </>
        }
      >
        {help.loading && !help.html ? (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-ink-3">
            <IconLoader className="size-4 animate-spin" /> {t('LOADING')}
          </div>
        ) : help.html ? (
          <div className="mc-prose" dangerouslySetInnerHTML={{ __html: help.html }} />
        ) : help.error ? (
          <Alert tone="danger" icon={<IconAlert />} title={t('HELP_LOAD_FAILED')}>
            <span className="font-mono text-xs break-words">{help.error}</span>
          </Alert>
        ) : (
          <EmptyState
            icon={<IconGlobe />}
            title={t('HELP_LOAD_FAILED')}
            hint={t('WAITING_FOR_GUIDANCE_HINT')}
          />
        )}
      </Card>

      <footer className="flex flex-col items-center gap-1.5 py-2 text-center">
        <div className="flex items-center gap-2">
          <Badge tone="brand">v{meta.version}</Badge>
          <Badge tone="neutral">{meta.platform}</Badge>
        </div>
        <p className="text-xs text-ink-3">{t('CREDITS')}</p>
      </footer>
    </div>
  )
}
