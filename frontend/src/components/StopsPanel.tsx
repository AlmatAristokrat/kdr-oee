import type { RefObject } from 'react'
import type { LiveMetrics, StopListItem } from '../api'
import { CATEGORY_COLORS, categoryLabel } from '../categories'
import { fmtDuration, fmtTime } from '../format'
import { IconAlert, IconChevronRight, IconSparkles } from './icons'

type Props = {
  stops: StopListItem[]
  live: LiveMetrics | null
  started: boolean
  selectedStopId: string | null
  onSelect: (recordId: string) => void
  panelRef: RefObject<HTMLElement | null>
  highlighted: boolean
}

export function StopsPanel({
  stops,
  live,
  started,
  selectedStopId,
  onSelect,
  panelRef,
  highlighted,
}: Props) {
  const pending = stops.filter((stop) => !stop.decided_by_master).length
  const pendingVerb = pending === 1 ? 'ждёт' : 'ждут'
  const asOfMs = live?.as_of ? new Date(live.as_of).getTime() : null
  const durationOf = (stop: StopListItem) =>
    !stop.end && asOfMs !== null
      ? Math.max(0, (asOfMs - new Date(stop.start).getTime()) / 60000)
      : stop.duration_min

  return (
    <section
      ref={panelRef}
      className={`panel stops-panel${highlighted ? ' is-highlighted' : ''}`}
    >
      <div className="panel-head">
        <div>
          <span className="eyebrow">Журнал смены</span>
          <h2>Остановки</h2>
        </div>
        <span className="panel-badge">{stops.length}</span>
      </div>

      <p className="stops-intro">
        {pending > 0 ? (
          <>
            <IconSparkles size={14} />
            {pending} {pendingVerb} проверки мастером
          </>
        ) : stops.length === 0 ? (
          'Остановок пока нет'
        ) : (
          'Все причины подтверждены'
        )}
      </p>

      <div className="stops-list">
        {stops.length === 0 && (
          <div className="stops-empty">
            <span className="stops-empty-mark">{started ? '✓' : '◷'}</span>
            <strong>{started ? 'Остановок нет' : 'Смена ещё не началась'}</strong>
            <span>
              {started
                ? 'Смена идёт без простоев — так держать.'
                : 'Как только станок пришлёт события, они появятся здесь.'}
            </span>
          </div>
        )}

        {stops.map((stop) => {
          const category = stop.final_category
          const color = category ? CATEGORY_COLORS[category] : '#b7791f'
          const isOpen = stop.end === null
          const aiDiffers =
            stop.ai_category && stop.final_category && stop.ai_category !== stop.final_category
          return (
            <button
              type="button"
              key={stop.record_id}
              className={[
                'stop-row',
                selectedStopId === stop.record_id ? 'is-selected' : '',
                stop.needs_clarification ? 'needs-clarification' : '',
                isOpen ? 'is-open' : '',
              ]
                .filter(Boolean)
                .join(' ')}
              onClick={() => onSelect(stop.record_id)}
              aria-pressed={selectedStopId === stop.record_id}
            >
              <span className="stop-rail" style={{ background: color }} />
              <span className="stop-main">
                <span className="stop-time mono">
                  {fmtTime(stop.start)}
                  <span className="stop-arrow">→</span>
                  {stop.end ? fmtTime(stop.end) : <span className="live-now">сейчас</span>}
                  {isOpen && <span className="live-now-dot" />}
                </span>
                <span className="stop-tags">
                  <span
                    className="category-chip"
                    style={{
                      color,
                      borderColor: `${color}55`,
                      background: `${color}14`,
                    }}
                  >
                    {categoryLabel(category)}
                  </span>
                  {stop.decided_by_master ? (
                    <span className="soft-badge is-master">мастер</span>
                  ) : stop.ai_category ? (
                    <span className="soft-badge is-ai">ИИ</span>
                  ) : (
                    <span className="soft-badge">анализ</span>
                  )}
                  {stop.needs_clarification && (
                    <span className="soft-badge is-warn">
                      <IconAlert size={11} />
                      уточнить
                    </span>
                  )}
                </span>
              </span>
              <span className="stop-side">
                <span className="stop-duration">{fmtDuration(durationOf(stop))}</span>
                <span className="stop-side-note">
                  {aiDiffers ? `ИИ: ${categoryLabel(stop.ai_category)}` : stop.decided_by_master ? 'подтверждено' : 'на проверку'}
                </span>
              </span>
              <IconChevronRight size={16} className="stop-chevron" />
            </button>
          )
        })}
      </div>

      <div className="stops-foot">
        <span className="stops-foot-mark" />
        Выберите остановку, чтобы увидеть сообщение станка, заметку мастера и вывод ИИ.
      </div>
    </section>
  )
}
