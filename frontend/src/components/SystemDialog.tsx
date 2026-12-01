import { useEffect, useRef, useState } from 'react'
import { API_BASE, fetchHealth, type HealthInfo } from '../api'
import { IconAlert, IconArrowRight, IconInfo, IconRefresh, IconX } from './icons'

type Props = {
  onClose: () => void
}

const readyLabel = (ready: boolean | undefined, available: string, unavailable: string): string => {
  if (ready === undefined) return '—'
  return ready ? available : unavailable
}

/** Только поля `/api/health`: шины и других служебных подробностей в ответе нет. */
export function SystemDialog({ onClose }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const openerRef = useRef<HTMLElement | null>(null)
  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [nonce, setNonce] = useState(0)

  useEffect(() => {
    openerRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current
    if (dialog && !dialog.open) {
      if (typeof dialog.showModal === 'function') dialog.showModal()
      else dialog.setAttribute('open', '')
    }
    dialog?.querySelector<HTMLElement>('.sheet-head .icon-button')?.focus()
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previous
    }
  }, [])

  const reload = () => {
    setLoading(true)
    setNonce((value) => value + 1)
  }

  useEffect(() => {
    let cancelled = false
    fetchHealth()
      .then((info) => {
        if (cancelled) return
        setHealth(info)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Не удалось получить состояние системы')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [nonce])

  const handleClosed = () => {
    const opener = openerRef.current
    onClose()
    if (opener?.isConnected) window.requestAnimationFrame(() => opener.focus())
  }

  const close = () => {
    const dialog = dialogRef.current
    if (!dialog?.open) return
    if (typeof dialog.close === 'function') dialog.close()
    else {
      dialog.removeAttribute('open')
      handleClosed()
    }
  }

  const docsUrl = `${API_BASE}/docs`
  const dbOk = health?.db === 'ok'

  return (
    <dialog
      ref={dialogRef}
      className="import-dialog system-dialog"
      aria-labelledby="system-dialog-title"
      onClose={handleClosed}
      onClick={(event) => {
        if (event.target === dialogRef.current) close()
      }}
    >
      <div className="import-sheet system-sheet">
        <header className="sheet-head">
          <div>
            <span className="eyebrow">Служебное</span>
            <h2 id="system-dialog-title">Система</h2>
          </div>
          <button
            type="button"
            className="icon-button"
            onClick={close}
            aria-label="Закрыть панель системы"
          >
            <IconX size={18} />
          </button>
        </header>

        {loading && health === null ? (
          <div className="boot-loader">
            <span className="boot-ring" />
            <span>Читаем состояние системы…</span>
          </div>
        ) : health === null ? (
          <section className="drawer-error" role="alert">
            <IconAlert size={20} />
            <strong>Система не отвечает</strong>
            <p>{error}</p>
            <button type="button" className="primary-button" onClick={reload}>
              <IconRefresh size={16} />
              Повторить
            </button>
          </section>
        ) : (
          <>
            {error && (
              <div className="notice is-warning">
                <IconAlert size={15} />
                <span>Не удалось обновить: {error}. Показаны последние данные.</span>
                <button type="button" className="notice-action" onClick={reload}>
                  Повторить
                </button>
              </div>
            )}

            <dl className="system-grid">
              <div>
                <dt>Версия</dt>
                <dd className="mono">{health.version ?? '—'}</dd>
              </div>
              <div>
                <dt>База данных</dt>
                <dd className={`mono ${dbOk ? 'is-ok' : 'is-error'}`}>{health.db ?? '—'}</dd>
              </div>
              <div>
                <dt>Провайдер модели</dt>
                <dd>{health.llm_provider || '—'}</dd>
              </div>
              <div>
                <dt>Модель</dt>
                <dd>{health.llm_model || 'не задана'}</dd>
              </div>
              <div>
                <dt>Готовность LLM</dt>
                <dd>{readyLabel(health.llm_ready, 'готова', 'недоступна')}</dd>
              </div>
              <div>
                <dt>Эмбеддинги</dt>
                <dd>
                  {readyLabel(health.embeddings_ready, 'готовы', 'недоступны')}
                  {health.embeddings_model ? ` · ${health.embeddings_model}` : ''}
                </dd>
              </div>
            </dl>

            <div className={`notice${health.llm_ready ? '' : ' is-warning'}`}>
              {health.llm_ready ? <IconInfo size={15} /> : <IconAlert size={15} />}
              <span>
                {health.llm_ready
                  ? 'Модель доступна: причины остановок размечает LLM, при сбое вызова — эмбеддинги и правила.'
                  : 'Модель недоступна — без модели работают правила: причины остановок размечаются правилами, экран и OEE работают.'}
              </span>
            </div>

            <div className="system-foot">
              <a className="ghost-button system-docs" href={docsUrl} target="_blank" rel="noreferrer">
                Документация API
                <IconArrowRight size={14} />
              </a>
              <span className="mono system-base">{API_BASE || window.location.origin}</span>
            </div>
          </>
        )}
      </div>
    </dialog>
  )
}
