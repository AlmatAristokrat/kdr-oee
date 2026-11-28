import type { LiveMetrics, ShiftSummary, StopListItem, Timeline as TimelineData } from '../api'
import { CATEGORY_COLORS, categoryLabel } from '../categories'
import { fmtDuration, fmtNum, fmtTime, stateLabel } from '../format'
import { IconActivity, IconClock, IconMessage, IconNote } from './icons'

type Props = {
  timeline: TimelineData
  stops: StopListItem[]
  summary: ShiftSummary
  live: LiveMetrics | null
  selectedStopId: string | null
  onSelectStop: (recordId: string) => void
}

const clamp = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, value))

export function Timeline({
  timeline,
  stops,
  summary,
  live,
  selectedStopId,
  onSelectStop,
}: Props) {
  const startMs = new Date(timeline.start).getTime()
  const endMs = new Date(timeline.end).getTime()
  const span = Math.max(endMs - startMs, 1)
  const pos = (iso: string) => clamp(((new Date(iso).getTime() - startMs) / span) * 100, 0, 100)
  const nowMs = live?.as_of ? new Date(live.as_of).getTime() : null
  const showNow =
    nowMs !== null && nowMs > startMs && nowMs < endMs && Boolean(live?.current_state)
  const nowPos = nowMs === null ? 0 : pos(new Date(nowMs).toISOString())

  const stopsById = new Map(stops.map((stop) => [stop.record_id, stop]))
  const runMin = live?.run_min ?? summary.run_min
  const downtimeMin = live?.downtime_min ?? summary.downtime_min
  const noSignalMin = live?.no_signal_min ?? summary.no_signal_min
  const hours = span / 3_600_000
  const step = hours > 12 ? 3 : hours > 6 ? 2 : 1
  const ticks: { iso: string; position: number }[] = []
  for (let offset = 0; offset <= hours + 0.01; offset += step) {
    const iso = new Date(startMs + offset * 3_600_000).toISOString()
    ticks.push({ iso, position: clamp((offset / hours) * 100, 0, 100) })
  }
  if (ticks[ticks.length - 1]?.position !== 100) {
    ticks.push({ iso: new Date(endMs).toISOString(), position: 100 })
  }

  return (
    <section className="panel timeline-panel">
      <div className="panel-head timeline-head">
        <div>
          <span className="eyebrow">Что происходило на линии</span>
          <h2>Таймлайн смены</h2>
        </div>
        <div className="timeline-legend">
          <span className="legend-item">
            <i className="legend-dot run" /> Работа
          </span>
          <span className="legend-item">
            <i className="legend-dot stop" /> Простой
          </span>
          <span className="legend-item">
            <i className="legend-dot break" /> Перерыв
          </span>
          <span className="legend-item">
            <i className="legend-dot no-signal" /> Нет связи
          </span>
        </div>
      </div>

      <div className="timeline-scroll">
        <div className="timeline-inner">
          <div className="timeline-axes" aria-hidden="true">
            {ticks.map((tick) => (
              <span
                key={`${tick.iso}-${tick.position}`}
                className="timeline-tick"
                style={{ left: `${tick.position}%` }}
              >
                {fmtTime(tick.iso)}
              </span>
            ))}
          </div>

          <div className="timeline-track">
            <div className="timeline-bar" aria-label="Интервалы состояний станка">
              {timeline.intervals.length === 0 && (
                <span className="timeline-empty">Смена ещё не началась</span>
              )}
              {timeline.intervals.map((interval) => {
                const left = pos(interval.start)
                const right = interval.end
                  ? pos(interval.end)
                  : live?.current_state
                    ? nowPos
                    : 100
                const width = Math.max(right - left, 0.18)
                const stop = interval.state === 'STOP' ? stopsById.get(interval.record_id) : undefined
                const category = stop?.final_category ?? null
                const isOpen = !interval.end
                const classes = [
                  'timeline-seg',
                  `state-${interval.state.toLowerCase()}`,
                  interval.state === 'STOP' ? 'is-stop' : '',
                  interval.state === 'STOP' && !category ? 'is-unclassified' : '',
                  selectedStopId === interval.record_id ? 'is-selected' : '',
                  isOpen ? 'is-open' : '',
                ]
                  .filter(Boolean)
                  .join(' ')
                const title = [
                  `${stateLabel(interval.state)} · ${fmtTime(interval.start)}–${
                    interval.end ? fmtTime(interval.end) : 'сейчас'
                  }`,
                  interval.duration_min !== null ? fmtDuration(interval.duration_min) : '',
                  stop ? categoryLabel(category) : '',
                ]
                  .filter(Boolean)
                  .join(' · ')

                const style = category
                  ? { left: `${left}%`, width: `${width}%`, background: CATEGORY_COLORS[category] }
                  : { left: `${left}%`, width: `${width}%` }

                if (interval.state === 'STOP') {
                  return (
                    <button
                      type="button"
                      key={interval.record_id}
                      className={classes}
                      style={style}
                      title={title}
                      aria-label={`Остановка ${interval.record_id}. ${title}`}
                      onClick={() => onSelectStop(interval.record_id)}
                    >
                      {isOpen && <span className="seg-pulse" />}
                    </button>
                  )
                }
                return (
                  <span
                    key={interval.record_id}
                    className={classes}
                    style={style}
                    title={title}
                  />
                )
              })}
            </div>

            {showNow && (
              <span className="timeline-now" style={{ left: `${nowPos}%` }}>
                <span className="timeline-now-dot" />
                <span className="timeline-now-label">сейчас</span>
              </span>
            )}

            <div className="timeline-markers" aria-hidden="true">
              {timeline.messages.map((message) => (
                <span
                  key={message.record_id}
                  className="marker marker-message"
                  style={{ left: `${pos(message.time)}%` }}
                  title={`${message.record_id} · ${fmtTime(message.time)} · ${message.text}`}
                >
                  <IconMessage size={9} />
                </span>
              ))}
            </div>

            <div className="timeline-notes" aria-label="Заметки мастера">
              {timeline.notes.map((note) => (
                <span
                  key={note.record_id}
                  className="note-range"
                  style={{
                    left: `${pos(note.start)}%`,
                    width: `${Math.max(pos(note.end) - pos(note.start), 0.3)}%`,
                  }}
                  title={`${note.record_id} · ${fmtTime(note.start)}–${fmtTime(note.end)} · ${note.text}`}
                >
                  <IconNote size={9} />
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="timeline-stats">
        <span className="timeline-stat">
          <IconActivity size={14} />
          Работа <strong>{fmtNum(runMin)} мин</strong>
        </span>
        <span className="timeline-stat is-stop">
          <IconClock size={14} />
          Простой <strong>{fmtNum(downtimeMin)} мин</strong>
        </span>
        <span className="timeline-stat">
          Перерыв <strong>{fmtNum(summary.break_min)} мин</strong>
        </span>
        {noSignalMin > 0 && (
          <span className="timeline-stat is-alert">
            Нет связи <strong>{fmtNum(noSignalMin)} мин</strong>
          </span>
        )}
        <span className="timeline-stat is-end">
          План <strong>{fmtNum(summary.observed_planned_min)} мин</strong>
        </span>
      </div>
    </section>
  )
}
