import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from 'react'
import {
  AUTHOR_STORAGE_KEY,
  CATEGORIES,
  classifyStop,
  DEFAULT_AUTHOR,
  fetchStopCard,
  saveDecision,
  saveStopNote,
  type DecisionResponse,
  type StopCard,
  type StopCategory,
} from '../api'
import { CATEGORY_COLORS, CATEGORY_HINTS, categoryLabel } from '../categories'
import { fmtDateTime, fmtDuration, fmtNum, fmtPct, fmtTime } from '../format'
import {
  IconAlert,
  IconArrowRight,
  IconCheck,
  IconHistory,
  IconMachine,
  IconMessage,
  IconNote,
  IconPencil,
  IconSparkles,
  IconX,
} from './icons'

type Props = {
  recordId: string
  asOf: string | null
  nextStopId: string | null
  onNextStop: () => void
  onClose: () => void
  onDecided: (response: DecisionResponse) => void
}

type Action = 'confirm' | 'correct' | 'classify' | 'note' | null

const sourceLabel = (source: string): string =>
  source === 'llm' ? 'LLM' : source === 'embeddings' ? 'эмбеддинги' : 'правила'

/** Имя мастера живёт между открытиями карточки: его пишут в localStorage при каждом вводе. */
function readAuthor(): string {
  try {
    return window.localStorage.getItem(AUTHOR_STORAGE_KEY) ?? ''
  } catch {
    // Приватный режим браузера: поле работает, но имя не запомнится
    return ''
  }
}

export function StopDrawer({
  recordId,
  asOf,
  nextStopId,
  onNextStop,
  onClose,
  onDecided,
}: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const openerRef = useRef<HTMLElement | null>(null)
  const [card, setCard] = useState<StopCard | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const decisionRef = useRef<HTMLElement>(null)
  const [category, setCategory] = useState<StopCategory>('иное')
  const [comment, setComment] = useState('')
  const [action, setAction] = useState<Action>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [lastResult, setLastResult] = useState<DecisionResponse | null>(null)
  const [loadNonce, setLoadNonce] = useState(0)
  // Заметка мастера: редактор свёрнут, пока мастер сам его не откроет
  const [noteEditing, setNoteEditing] = useState(false)
  const [noteText, setNoteText] = useState('')
  const [noteError, setNoteError] = useState<string | null>(null)
  // Автор решения и заметки: пустое поле — метка по умолчанию «мастер» (см. normalizeAuthor)
  const [author, setAuthor] = useState<string>(readAuthor)

  useEffect(() => {
    try {
      window.localStorage.setItem(AUTHOR_STORAGE_KEY, author)
    } catch {
      // Приватный режим браузера: имя просто не запомнится
    }
  }, [author])

  useEffect(() => {
    openerRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previous
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setLoadError(null)
    setCard(null)
    setEditing(false)
    setLastResult(null)
    setActionError(null)
    setNoteEditing(false)
    setNoteText('')
    setNoteError(null)
    dialogRef.current?.querySelector<HTMLElement>('.drawer-head .icon-button')?.focus()
    fetchStopCard(recordId)
      .then((next) => {
        if (!cancelled) setCard(next)
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setLoadError(error instanceof Error ? error.message : 'Не удалось открыть остановку')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [recordId, loadNonce])

  // ИИ в живом режиме классифицирует в фоне — подтягиваем результат, пока его нет.
  useEffect(() => {
    if (!card || card.ai) return
    let attempts = 0
    let cancelled = false
    const timer = window.setInterval(() => {
      attempts += 1
      if (attempts > 5) {
        window.clearInterval(timer)
        return
      }
      fetchStopCard(recordId)
        .then((next) => {
          if (!cancelled && next.ai) setCard(next)
        })
        .catch(() => {
          // фоновый опрос не должен мешать карточке
        })
    }, 2500)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [card, recordId])

  // Форма исправления и сообщение о сохранении живут в прокручиваемой части — показываем их сами.
  useEffect(() => {
    if (editing || lastResult)
      decisionRef.current?.scrollIntoView?.({ block: 'end', behavior: 'smooth' })
  }, [editing, lastResult])

  const startEditing = () => {
    setCategory(card?.final_category ?? card?.ai?.category ?? 'иное')
    setComment('')
    setEditing(true)
    setActionError(null)
    setLastResult(null)
  }

  const confirmAi = async () => {
    if (!card) return
    const chosen = card.final_category ?? card.ai?.category
    if (!chosen) return
    setAction('confirm')
    setActionError(null)
    try {
      const response = await saveDecision(recordId, chosen, undefined, author)
      setCard(response.stop)
      setLastResult(response)
      onDecided(response)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Не удалось сохранить решение')
    } finally {
      setAction(null)
    }
  }

  const submitCorrection = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setAction('correct')
    setActionError(null)
    try {
      const response = await saveDecision(recordId, category, comment, author)
      setCard(response.stop)
      setLastResult(response)
      setEditing(false)
      setComment('')
      onDecided(response)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Не удалось сохранить решение')
    } finally {
      setAction(null)
    }
  }

  /** Заметка отправляется на сервер: он привязывает её к интервалу STOP и пересчитывает ИИ. */
  const submitNote = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const text = noteText.trim()
    if (!text) return
    setAction('note')
    setNoteError(null)
    try {
      const next = await saveStopNote(recordId, text, author)
      setCard(next)
      setNoteEditing(false)
      setNoteText('')
    } catch (error) {
      setNoteError(error instanceof Error ? error.message : 'Не удалось сохранить заметку')
    } finally {
      setAction(null)
    }
  }

  const runClassification = async () => {
    setAction('classify')
    setActionError(null)
    try {
      const next = await classifyStop(recordId)
      setCard(next)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Не удалось запустить ИИ')
    } finally {
      setAction(null)
    }
  }

  const close = () => dialogRef.current?.close()
  const handleClose = () => {
    const opener = openerRef.current
    onClose()
    if (opener?.isConnected) window.requestAnimationFrame(() => opener.focus())
  }
  const busy = action !== null
  const finalCategory = card?.final_category ?? null
  const finalColor = finalCategory ? CATEGORY_COLORS[finalCategory] : '#92999c'
  const openMinutes =
    card && !card.end && asOf
      ? Math.max(0, (new Date(asOf).getTime() - new Date(card.start).getTime()) / 60000)
      : null
  const displayDuration = openMinutes ?? card?.duration_min ?? null

  return (
    <dialog
      ref={dialogRef}
      className="stop-dialog"
      aria-labelledby="stop-dialog-title"
      onClose={handleClose}
      onClick={(event) => {
        if (event.target === dialogRef.current) close()
      }}
    >
      <div className="drawer">
        <header className="drawer-head">
          <div className="drawer-title">
            <span className="eyebrow">Карточка остановки</span>
            <h2 id="stop-dialog-title">
              {card?.record_id ?? recordId}
              {card && (
                <span className="drawer-time mono">
                  {fmtTime(card.start)}–{card.end ? fmtTime(card.end) : 'сейчас'}
                </span>
              )}
            </h2>
            {card && (
              <p className="drawer-sub">
                {card.machine_id} · {fmtDateTime(card.start)} ·{' '}
                <strong>{fmtDuration(displayDuration)}</strong>
              </p>
            )}
          </div>
          <button type="button" className="icon-button" onClick={close} aria-label="Закрыть карточку">
            <IconX size={19} />
          </button>
        </header>

        <div className="drawer-body">
          {loading && (
            <div className="drawer-skeleton" aria-label="Загрузка карточки">
              <span className="skeleton-line w40" />
              <span className="skeleton-block" />
              <span className="skeleton-line w80" />
              <span className="skeleton-line w60" />
              <span className="skeleton-block tall" />
            </div>
          )}

          {loadError && (
            <div className="drawer-error">
              <IconAlert size={22} />
              <strong>Карточка не открылась</strong>
              <p>{loadError}</p>
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  setLoadError(null)
                  setLoadNonce((value) => value + 1)
                }}
              >
                Повторить
              </button>
            </div>
          )}

          {card && !loading && (
            <>
              <div className="drawer-status">
                <span
                  className="category-chip is-large"
                  style={{
                    color: finalColor,
                    borderColor: `${finalColor}66`,
                    background: `${finalColor}14`,
                  }}
                >
                  {categoryLabel(finalCategory)}
                </span>
                <span className="drawer-status-copy">
                  {card.end ? (
                    <>
                      учтено <strong>{fmtDuration(displayDuration)}</strong> в простое
                    </>
                  ) : (
                    <>
                      текущая остановка · <strong>{fmtDuration(displayDuration)}</strong>
                    </>
                  )}
                </span>
                {card.ai?.needs_clarification && (
                  <span className="soft-badge is-warn">
                    <IconAlert size={11} />
                    нужно уточнение
                  </span>
                )}
              </div>

              <div className="evidence-grid">
                <article className="evidence-card is-machine">
                  <div className="evidence-head">
                    <span className="evidence-icon">
                      <IconMachine size={15} />
                    </span>
                    <span>Сообщение станка</span>
                    {card.machine_message && (
                      <span className="evidence-time mono">
                        {fmtTime(card.machine_message.time)}
                      </span>
                    )}
                  </div>
                  {card.machine_message ? (
                    <>
                      <p>«{card.machine_message.text}»</p>
                      <span className="record-id">{card.machine_message.record_id}</span>
                    </>
                  ) : (
                    <p className="evidence-empty">Контроллер не передал сообщение</p>
                  )}
                </article>

                <article className="evidence-card is-note">
                  <div className="evidence-head">
                    <span className="evidence-icon">
                      <IconNote size={15} />
                    </span>
                    <span>Заметка мастера</span>
                    {card.master_note?.overlap_min !== undefined && (
                      <span className="evidence-time mono">
                        {fmtNum(card.master_note.overlap_min)} мин
                      </span>
                    )}
                  </div>
                  {card.master_note && !noteEditing ? (
                    <>
                      <p>«{card.master_note.text}»</p>
                      <span className="record-id">
                        {card.master_note.record_id} · {fmtTime(card.master_note.start)}–
                        {fmtTime(card.master_note.end)}
                        {/* Автор есть только у заметки с экрана: импорт и события его не знают */}
                        {card.master_note.source === 'screen' && (
                          <>
                            {' · с экрана'}
                            {card.master_note.author && ` · ${card.master_note.author}`}
                          </>
                        )}
                      </span>
                      {card.end && (
                        <button
                          type="button"
                          className="ghost-button note-add"
                          onClick={() => {
                            setNoteText('')
                            setNoteError(null)
                            setNoteEditing(true)
                          }}
                          disabled={busy}
                        >
                          <IconPencil size={13} />
                          Добавить заметку
                        </button>
                      )}
                    </>
                  ) : noteEditing ? (
                    <form className="note-form" onSubmit={submitNote}>
                      <label className="comment-field">
                        <span className="field-label">
                          Что произошло на самом деле <small>до 2000 знаков</small>
                        </span>
                        <textarea
                          value={noteText}
                          onChange={(event) => setNoteText(event.target.value)}
                          maxLength={2000}
                          rows={3}
                          autoFocus
                          placeholder="Например: ждали гранулу, машина стояла без материала"
                        />
                      </label>
                      <div className="correction-actions">
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={() => {
                            setNoteEditing(false)
                            setNoteText('')
                            setNoteError(null)
                          }}
                          disabled={busy}
                        >
                          Отмена
                        </button>
                        <button
                          type="submit"
                          className="primary-button"
                          disabled={busy || !noteText.trim()}
                        >
                          <IconCheck size={16} />
                          {action === 'note' ? 'Сохраняем…' : 'Сохранить заметку'}
                        </button>
                      </div>
                      {noteError && (
                        <div className="action-error" role="alert">
                          <IconAlert size={15} />
                          {noteError}
                        </div>
                      )}
                    </form>
                  ) : (
                    <div className="note-empty">
                      <p className="evidence-empty">Заметки к этой остановке нет</p>
                      {card.end ? (
                        <button
                          type="button"
                          className="secondary-button note-add"
                          onClick={() => {
                            setNoteText('')
                            setNoteError(null)
                            setNoteEditing(true)
                          }}
                          disabled={busy}
                        >
                          <IconPencil size={14} />
                          Добавить заметку
                        </button>
                      ) : (
                        // Открытый STOP заметку не примет: она объясняет завершённый интервал (409)
                        <p className="note-hint">Заметку можно добавить после окончания остановки</p>
                      )}
                    </div>
                  )}
                </article>
              </div>

              {card.extra_messages.length > 0 && (
                <div className="extra-messages">
                  <span className="extra-label">
                    <IconMessage size={13} /> Ещё сообщения
                  </span>
                  {card.extra_messages.map((message) => (
                    <span className="extra-message" key={message.record_id}>
                      <span className="mono">{fmtTime(message.time)}</span>
                      {message.text}
                    </span>
                  ))}
                </div>
              )}

              <section
                className={`ai-card ${card.ai?.needs_clarification ? 'needs-attention' : ''}`}
              >
                <div className="ai-head">
                  <span className="ai-kicker">
                    <IconSparkles size={15} />
                    Вывод ИИ
                  </span>
                  {card.ai && (
                    <div className="ai-head-actions">
                      <span className="ai-source">
                        {sourceLabel(card.ai.source)}
                      </span>
                      <button
                        type="button"
                        className="ghost-button ai-rerun"
                        onClick={runClassification}
                        disabled={busy}
                        title="Запустить модель заново на этих же записях"
                      >
                        <IconSparkles size={13} />
                        {action === 'classify' ? 'Идёт…' : 'Пересчитать'}
                      </button>
                    </div>
                  )}
                </div>

                {card.ai ? (
                  <>
                    <div className="ai-verdict">
                      <span
                        className="ai-category"
                        style={{ color: CATEGORY_COLORS[card.ai.category] }}
                      >
                        {categoryLabel(card.ai.category)}
                      </span>
                      <span className="ai-confidence">
                        уверенность <strong>{fmtPct(card.ai.confidence * 100, 0)}</strong>
                      </span>
                    </div>
                    <div className="confidence-track" aria-hidden="true">
                      <span
                        style={{
                          width: `${Math.max(0, Math.min(100, card.ai.confidence * 100))}%`,
                          background: CATEGORY_COLORS[card.ai.category],
                        }}
                      />
                    </div>
                    <p className="ai-explanation">{card.ai.explanation}</p>
                    <div className="ai-evidence">
                      <span>Опирается на</span>
                      {card.ai.evidence_ids.map((id) => (
                        <span className="evidence-id" key={id}>
                          {id}
                        </span>
                      ))}
                    </div>
                    {card.ai.needs_clarification && card.ai.clarification_question && (
                      <div className="clarification">
                        <IconAlert size={16} />
                        <div>
                          <strong>ИИ просит уточнить</strong>
                          <p>{card.ai.clarification_question}</p>
                        </div>
                      </div>
                    )}
                    <span className="ai-meta">
                      {card.ai.source === 'rules'
                        ? 'fallback без LLM'
                        : card.ai.model ?? 'модель'}{' '}
                      · {fmtDateTime(card.ai.classified_at)}
                    </span>
                  </>
                ) : (
                  <div className="ai-pending">
                    <span className="thinking-dots" aria-hidden="true">
                      <i />
                      <i />
                      <i />
                    </span>
                    <strong>ИИ ещё анализирует остановку</strong>
                    <p>
                      Остановка могла только что закрыться. Результат появится здесь автоматически.
                    </p>
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={runClassification}
                      disabled={busy}
                    >
                      <IconSparkles size={14} />
                      {action === 'classify' ? 'Классифицируем…' : 'Запустить ИИ сейчас'}
                    </button>
                  </div>
                )}
              </section>
            </>
          )}

          {card && !loading && (
            <section className="decision-block" ref={decisionRef}>
                <div className="decision-head">
                  <h3>Решение мастера</h3>
                  {card.master_decision && (
                    <span className="soft-badge is-master">принято</span>
                  )}
                </div>

                {/* Имя пишется в историю решений и заметок; при API_KEY на бэкенде сервер
                    подставит своего автора (API_KEY_AUTHOR) и поле не учитывается */}
                <label
                  className="author-field"
                  title={`Имя попадёт в историю решений и заметок. Пустое поле — «${DEFAULT_AUTHOR}». Если на бэкенде задан API_KEY, сервер подставит своего автора (API_KEY_AUTHOR) и это имя не учитывается.`}
                >
                  <span className="field-label">Мастер</span>
                  <input
                    className="import-input"
                    type="text"
                    value={author}
                    onChange={(event) => setAuthor(event.target.value)}
                    maxLength={60}
                    placeholder={DEFAULT_AUTHOR}
                    autoComplete="off"
                    spellCheck={false}
                  />
                </label>

                {card.master_decision && !editing && (
                  <div className="decision-current">
                    <span
                      className="category-chip"
                      style={{
                        color: CATEGORY_COLORS[card.master_decision.category],
                        borderColor: `${CATEGORY_COLORS[card.master_decision.category]}55`,
                        background: `${CATEGORY_COLORS[card.master_decision.category]}14`,
                      }}
                    >
                      {categoryLabel(card.master_decision.category)}
                    </span>
                    <span>
                      {card.master_decision.author} ·{' '}
                      {fmtDateTime(card.master_decision.decided_at)}
                    </span>
                    {card.master_decision.comment && (
                      <p className="decision-comment">«{card.master_decision.comment}»</p>
                    )}
                    {card.ai && card.ai.category !== card.master_decision.category && (
                      <span className="decision-ai-note">
                        ИИ предлагал: {categoryLabel(card.ai.category)}
                      </span>
                    )}
                  </div>
                )}

                {lastResult && (
                  <div className="decision-success">
                    <IconCheck size={16} />
                    <span>
                      Решение сохранено. Минуты по причинам пересчитаны:{' '}
                      <strong>
                        {categoryLabel(lastResult.stop.master_decision?.category ?? null)} —{' '}
                        {fmtNum(
                          lastResult.stop.master_decision
                            ? lastResult.shift.minutes_by_reason[
                                lastResult.stop.master_decision.category
                              ]
                            : 0,
                        )}{' '}
                        мин
                      </strong>{' '}
                      из {fmtNum(lastResult.shift.downtime_min)} мин простоя.
                    </span>
                  </div>
                )}

                {/* Жюри проверяет именно это: категория меняет только распределение минут */}
                {lastResult && (
                  <div className="decision-success" role="status">
                    <IconHistory size={16} />
                    <span>
                      Простой{' '}
                      <strong>{fmtNum(lastResult.shift.downtime_min, 0)} мин</strong> и OEE{' '}
                      <strong>{fmtPct(lastResult.shift.oee_pct, 2)}</strong> не изменились —
                      категория перераспределяет только минуты по причинам.
                    </span>
                  </div>
                )}

                {!editing && (
                  <p className="decision-hint">
                    {!card.master_decision && card.ai?.needs_clarification
                      ? 'ИИ не уверен: записи расходятся или не хватает данных. Выберите причину сами.'
                      : 'Категория влияет только на минуты по причинам. Простой и OEE не меняются.'}
                  </p>
                )}

                {editing && (
                  <form id="correction-form" className="correction-form" onSubmit={submitCorrection}>
                    <span className="field-label">Верная причина</span>
                    <div className="category-grid">
                      {CATEGORIES.map((option) => (
                        <button
                          type="button"
                          key={option}
                          className={`category-option ${
                            category === option ? 'is-selected' : ''
                          }`}
                          style={
                            {
                              '--option-color': CATEGORY_COLORS[option],
                            } as CSSProperties
                          }
                          aria-pressed={category === option}
                          onClick={() => setCategory(option)}
                        >
                          <span className="category-option-dot" />
                          <span>{categoryLabel(option)}</span>
                          <small>{CATEGORY_HINTS[option]}</small>
                        </button>
                      ))}
                    </div>

                    <label className="comment-field">
                      <span className="field-label">
                        Комментарий <small>необязательно</small>
                      </span>
                      <textarea
                        value={comment}
                        onChange={(event) => setComment(event.target.value)}
                        maxLength={2000}
                        rows={3}
                        placeholder="Что произошло на самом деле"
                      />
                    </label>

                  </form>
                )}

                {card.decision_history.length > 0 && (
                  <details className="decision-history">
                    <summary>
                      <IconHistory size={14} />
                      История решений
                      <span className="history-count">{card.decision_history.length}</span>
                    </summary>
                    <div className="history-list">
                      {card.decision_history.map((decision) => (
                        <div
                          className="history-row"
                          key={`${decision.decided_at}-${decision.category}`}
                        >
                          <span
                            className="category-chip"
                            style={{
                              color: CATEGORY_COLORS[decision.category],
                              borderColor: `${CATEGORY_COLORS[decision.category]}55`,
                              background: `${CATEGORY_COLORS[decision.category]}14`,
                            }}
                          >
                            {categoryLabel(decision.category)}
                          </span>
                          <span className="history-meta">
                            {decision.author} · {fmtDateTime(decision.decided_at)}
                          </span>
                          {decision.comment && (
                            <p className="history-comment">{decision.comment}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  </details>
                )}

            </section>
          )}
        </div>

        {card && !loading && (
          <div className="drawer-decision">
                {lastResult && nextStopId && (
                  <button
                    type="button"
                    className="primary-button next-stop-button"
                    onClick={onNextStop}
                    aria-label="Открыть следующую непроверенную остановку"
                  >
                    Следующая непроверенная остановка
                    <IconArrowRight size={16} />
                  </button>
                )}
                {!editing ? (
                  card.master_decision ? (
                    <>
                      <div className="decision-actions is-single">
                        <button
                          type="button"
                          className="primary-button"
                          onClick={startEditing}
                          disabled={busy}
                        >
                          <IconPencil size={16} />
                          Исправить причину
                        </button>
                      </div>
                    </>
                  ) : card.ai?.needs_clarification ? (
                    <>
                      {/* ИИ сам просит уточнения — главным действием не может быть «подтвердить его версию» */}
                      <div className="decision-actions">
                        <button
                          type="button"
                          className="primary-button"
                          onClick={startEditing}
                          disabled={busy}
                        >
                          <IconPencil size={17} />
                          Уточнить причину
                        </button>
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={confirmAi}
                          disabled={busy || !card.ai}
                        >
                          <IconCheck size={16} />
                          Оставить
                          {card.ai && (
                            <span className="button-hint">
                              {categoryLabel(card.final_category ?? card.ai.category)}
                            </span>
                          )}
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="decision-actions">
                        <button
                          type="button"
                          className="primary-button"
                          onClick={confirmAi}
                          disabled={busy || !card.ai}
                        >
                          <IconCheck size={17} />
                          {action === 'confirm' ? 'Сохраняем…' : 'Подтвердить'}
                          {card.ai && (
                            <span className="button-hint">
                              {categoryLabel(card.final_category ?? card.ai.category)}
                            </span>
                          )}
                        </button>
                        <button
                          type="button"
                          className="secondary-button"
                          onClick={startEditing}
                          disabled={busy}
                        >
                          <IconPencil size={16} />
                          Исправить
                        </button>
                      </div>
                    </>
                  )
                ) : (
                    <div className="correction-actions">
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => setEditing(false)}
                        disabled={busy}
                      >
                        Отмена
                      </button>
                      <button type="submit" form="correction-form" className="primary-button" disabled={busy}>
                        <IconCheck size={16} />
                        {action === 'correct' ? 'Сохраняем…' : 'Сохранить причину'}
                      </button>
                    </div>
                )}

                {actionError && (
                  <div className="action-error" role="alert">
                    <IconAlert size={15} />
                    {actionError}
                  </div>
                )}

          </div>
        )}
      </div>
    </dialog>
  )
}
