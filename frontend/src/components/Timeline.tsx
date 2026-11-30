import type { LiveMetrics, ShiftSummary, StopListItem, Timeline as TimelineData } from '../api'
import { CATEGORY_COLORS, categoryLabel } from '../categories'
import { fmtDuration, fmtInt, fmtTime, stateLabel } from '../format'
import { IconActivity, IconClock } from './icons'

type Props = {
  timeline: TimelineData
  stops: StopListItem[]
  summary: ShiftSummary
  live: LiveMetrics | null
  selectedStopId: string | null
  onSelectStop: (recordId: string) => void
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value))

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
  const showNow = nowMs !== null && nowMs > startMs && nowMs < endMs && Boolean(live?.current_state)
  const nowPos = nowMs === null ? 0 : pos(new Date(nowMs).toISOString())

  const stopsById = new Map(stops.map((stop) => [stop.record_id, stop]))
  const runMin = live?.run_min ?? summary.run_min
  const downtimeMin = live?.downtime_min ?? summary.downtime_min
  const noSignalMin = live?.no_signal_min ?? summary.no_signal_min

  const hours = span / 3_600_000
  const step = hours > 12 ? 3 : hours > 6 ? 2 : 1
  const ticks: { iso: string; position: number }[] = []
  for (let offset = 0; offset <= hours + 0.01; offset += step) {
    ticks.push({
      iso: new Date(startMs + offset * 3_600_000).toISOString(),
      position: clamp((offset / Math.max(hours, 0.001)) * 100, 0, 100),
    })
  }
  if (ticks[ticks.length - 1]?.position !== 100) {
    ticks.push({ iso: new Date(endMs).toISOString(), position: 100 })
  }

  const highlighted =
    stops.find((stop) => stop.record_id === selectedStopId) ??
    stops.find((stop) => stop.end === null) ??
    [...stops].sort((a, b) => b.duration_min - a.duration_min)[0] ??
    null
  const highlightCaption =
    highlighted && highlighted.record_id === selectedStopId
      ? 'Выбранная остановка'
      : highlighted && highlighted.end === null
        ? 'Текущая остановка'
        : 'Крупнейшая остановка'
  const highlightEnd = highlighted?.end ?? live?.as_of ?? timeline.end
  const highlightLeft = highlighted ? pos(highlighted.start) : 0
  const highlightWidth = highlighted ? Math.max(pos(highlightEnd) - highlightLeft, 1.2) : 0
  const highlightDuration = highlighted
    ? highlighted.end
      ? highlighted.duration_min
      : (new Date(highlightEnd).getTime() - new Date(highlighted.start).getTime()) / 60000
    : 0

  return (
    <section className="timeline-ribbon" aria-label="Таймлайн смены">
      <div className="timeline-ribbon-head">
        <span className="eyebrow">Таймлайн смены</span>
        {highlighted && (
          <button
            type="button"
            className="timeline-window-label"
            onClick={() => onSelectStop(highlighted.record_id)}
          >
            <span className="timeline-window-dot" />
            <span className="timeline-window-caption">{highlightCaption}:</span>
            {fmtTime(highlighted.start)}–{highlighted.end ? fmtTime(highlighted.end) : 'сейчас'}
            <span className="timeline-window-sep" aria-hidden="true">
              ·
            </span>
            <strong>{fmtDuration(highlightDuration)}</strong>
          </button>
        )}
        <div className="timeline-ribbon-stats">
          <span>
            <IconActivity size={13} /> Работа <strong>{fmtInt(Math.round(runMin))} мин</strong>
          </span>
          <span className="is-stop">
            <IconClock size={13} /> Простой <strong>{fmtInt(Math.round(downtimeMin))} мин</strong>
          </span>
          {noSignalMin > 0 && (
            <span className="is-alert">Нет связи <strong>{fmtInt(Math.round(noSignalMin))} мин</strong></span>
          )}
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
                const right = interval.end ? pos(interval.end) : live?.current_state ? nowPos : 100
                const width = Math.max(right - left, 0.18)
                const stop = interval.state === 'STOP' ? stopsById.get(interval.record_id) : undefined
                const category = stop?.final_category ?? null
                const isOpen = !interval.end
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

                return interval.state === 'STOP' ? (
                  <button
                    type="button"
                    key={interval.record_id}
                    className={classes}
                    style={style}
                    title={title}
                    aria-label={`Остановка ${interval.record_id}. ${title}`}
                    onClick={() => onSelectStop(interval.record_id)}
                  />
                ) : (
                  <span key={interval.record_id} className={classes} style={style} title={title} />
                )
              })}
            </div>

            {highlighted && (
              <button
                type="button"
                className="timeline-window"
                style={{ left: `${highlightLeft}%`, width: `${highlightWidth}%` }}
                onClick={() => onSelectStop(highlighted.record_id)}
                aria-label={`Открыть остановку ${highlighted.record_id}`}
              />
            )}

            {showNow && (
              <span className="timeline-now" style={{ left: `${nowPos}%` }}>
                <span className="timeline-now-dot" />
              </span>
            )}

            <div className="timeline-markers" aria-hidden="true">
              {timeline.messages.map((message) => (
                <span
                  key={message.record_id}
                  className="marker-message"
                  style={{ left: `${pos(message.time)}%` }}
                  title={`${message.record_id} · ${fmtTime(message.time)} · ${message.text}`}
                />
              ))}
              {timeline.notes.map((note) => (
                <span
                  key={note.record_id}
                  className="marker-note"
                  style={{
                    left: `${pos(note.start)}%`,
                    width: `${Math.max(pos(note.end) - pos(note.start), 0.3)}%`,
                  }}
                  title={`${note.record_id} · ${fmtTime(note.start)}–${fmtTime(note.end)} · ${note.text}`}
                />
              ))}
            </div>
          </div>
        </div>
      </div>

      <ul className="timeline-legend" aria-label="Обозначения на таймлайне">
        <li className="timeline-legend-item">
          <span className="timeline-legend-swatch is-run" aria-hidden="true" />
          работа
        </li>
        <li className="timeline-legend-item" title="Цвет полосы — причина простоя из панели причин">
          <span className="timeline-legend-swatch is-stop" aria-hidden="true" />
          остановка
        </li>
        <li className="timeline-legend-item">
          <span className="timeline-legend-swatch is-break" aria-hidden="true" />
          перерыв
        </li>
        <li className="timeline-legend-item">
          <span className="timeline-legend-swatch is-no-signal" aria-hidden="true" />
          нет связи
        </li>
        <li className="timeline-legend-item">
          <span className="timeline-legend-swatch is-message" aria-hidden="true" />
          сообщение станка
        </li>
        <li className="timeline-legend-item">
          <span className="timeline-legend-swatch is-note" aria-hidden="true" />
          заметка мастера
        </li>
      </ul>
    </section>
  )
}
