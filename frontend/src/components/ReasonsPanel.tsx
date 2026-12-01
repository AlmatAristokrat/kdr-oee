import { CATEGORIES, type LiveMetrics, type ShiftSummary, type SlowCycles, type StopListItem } from '../api'
import { CATEGORY_COLORS, categoryLabel } from '../categories'
import { fmtInt, fmtNum, fmtPct, plural } from '../format'
import { IconInfo, IconSparkles } from './icons'

type Props = {
  summary: ShiftSummary
  live: LiveMetrics | null
  stops: StopListItem[]
  slowCycles: SlowCycles | null
  reasonVersion: number
}

export function ReasonsPanel({ summary, live, stops, slowCycles, reasonVersion }: Props) {
  const total = live?.downtime_min ?? summary.downtime_min
  const unclassified = summary.unclassified_min
  const openMinutes = live ? Math.max(0, live.downtime_min - summary.downtime_min) : 0
  const stopsCount = live?.stops_count ?? summary.stops_count
  const segments = [
    ...CATEGORIES.map((category) => ({
      key: category,
      label: categoryLabel(category),
      minutes: summary.minutes_by_reason[category] ?? 0,
      color: CATEGORY_COLORS[category],
      isOpen: false,
    })),
    ...(unclassified > 0
      ? [
          {
            key: 'unclassified',
            label: 'Не классифицировано',
            minutes: unclassified,
            color: '#6d766e',
            isOpen: false,
          },
        ]
      : []),
    ...(openMinutes > 0
      ? [
          {
            key: 'open',
            label: 'Идёт остановка',
            minutes: openMinutes,
            color: '#b7791f',
            isOpen: true,
          },
        ]
      : []),
  ]
  const visible = segments.filter((segment) => segment.minutes > 0)
  const classifiedCount = stops.filter((stop) => stop.ai_category !== null).length
  const decidedCount = stops.filter((stop) => stop.decided_by_master).length
  const pendingCount = stops.length - decidedCount

  // Куда ушли изделия: теоретический максимум = годные + брак + потери простоя + потери на циклах.
  // Именно так формулирует кейс: «минута простоя = 4 несделанных изделия».
  const slowLost = slowCycles?.lost_pieces_equiv ?? 0
  const losses = [
    {
      key: 'good',
      label: 'Годные',
      pieces: summary.good ?? 0,
      color: 'var(--run)',
    },
    { key: 'rejected', label: 'Брак', pieces: summary.rejected ?? 0, color: 'var(--stop)' },
    {
      key: 'downtime',
      label: 'Потери простоя',
      pieces: summary.lost_pieces_downtime,
      color: 'var(--warn)',
    },
    { key: 'slow', label: 'Медленные циклы', pieces: slowLost, color: 'var(--steel)' },
  ]
  const lossesTotal = losses.reduce((sum, item) => sum + item.pieces, 0)

  return (
    <section className="panel reasons-panel">
      <div className="panel-head">
        <div>
          <span className="eyebrow">Почему не выполнен план</span>
          <h2>Минуты по причинам</h2>
        </div>
        <span className="panel-badge">
          {stopsCount} {plural(stopsCount, 'остановка', 'остановки', 'остановок')}
        </span>
      </div>

      <div className="reasons-total">
        <div>
          <span className="reasons-total-value">{fmtNum(total, Number.isInteger(total) ? 0 : 1)}</span>
          <span className="reasons-total-unit">мин</span>
        </div>
        <span className="reasons-total-label">
          простоя
          <small>{plural(Math.round(total), 'минута', 'минуты', 'минут')} вне работы</small>
        </span>
      </div>

      <div className="reason-stack" aria-hidden="true">
        {visible.length === 0 ? (
          <span className="reason-stack-empty" />
        ) : (
          visible.map((segment) => (
            <span
              key={segment.key}
              className={[
                'reason-segment',
                segment.key === 'unclassified' ? 'is-unclassified' : '',
                segment.isOpen ? 'is-open-stop' : '',
              ]
                .filter(Boolean)
                .join(' ')}
              style={{
                width: `${(segment.minutes / Math.max(total, 0.001)) * 100}%`,
                background: segment.color,
              }}
              title={`${segment.label}: ${fmtNum(segment.minutes)} мин`}
            />
          ))
        )}
      </div>

      <div className="reason-list" key={reasonVersion}>
        {segments.map((segment) => {
          const share = total > 0 ? (segment.minutes / total) * 100 : 0
          return (
            <div
              className={`reason-row ${segment.minutes === 0 ? 'is-empty' : ''}`}
              key={segment.key}
            >
              <span
                className={[
                  'reason-dot',
                  segment.key === 'unclassified' ? 'is-unclassified' : '',
                  segment.isOpen ? 'is-open-stop' : '',
                ]
                  .filter(Boolean)
                  .join(' ')}
                style={{ background: segment.color }}
              />
              <span className="reason-name">{segment.label}</span>
              <span className="reason-minutes">
                {fmtNum(segment.minutes, Number.isInteger(segment.minutes) ? 0 : 1)}
                <small>мин</small>
              </span>
              <span className="reason-share">{fmtPct(share)}</span>
            </div>
          )
        })}
      </div>

      {lossesTotal > 0 && (
        <div className="losses-block">
          <div className="losses-head">
            <span className="field-label">Куда ушли изделия</span>
            <span className="losses-total">
              {fmtInt(Math.round(lossesTotal))} шт — теоретический максимум
            </span>
          </div>

          <div className="reason-stack" aria-hidden="true">
            {losses.map((item) =>
              item.pieces > 0 ? (
                <span
                  key={item.key}
                  className="reason-segment"
                  style={{
                    width: `${(item.pieces / lossesTotal) * 100}%`,
                    background: item.color,
                  }}
                  title={`${item.label}: ${fmtInt(Math.round(item.pieces))} шт`}
                />
              ) : null,
            )}
          </div>

          <div className="reason-list">
            {losses.map((item) => (
              <div className={`reason-row ${item.pieces === 0 ? 'is-empty' : ''}`} key={item.key}>
                <span className="reason-dot" style={{ background: item.color }} />
                <span className="reason-name">{item.label}</span>
                <span className="reason-minutes">
                  {fmtInt(Math.round(item.pieces))}
                  <small>шт</small>
                </span>
                <span className="reason-share">
                  {fmtPct((item.pieces / lossesTotal) * 100)}
                </span>
              </div>
            ))}
          </div>

          <div className="panel-note">
            <IconInfo size={14} />
            <span>
              План {fmtInt(summary.target_good)} → факт {fmtInt(summary.good ?? 0)} → недовыпуск{' '}
              <strong>{fmtInt(summary.shortfall ?? 0)} шт</strong>. Потери простоя считаются по
              идеальному циклу: {fmtNum(summary.inputs.ideal_time_per_piece_s.value, 0)} с на
              изделие.
            </span>
          </div>
        </div>
      )}

      {stops.length > 0 && (
        <div className="reasons-ai">
          <span className="reasons-ai-icon">
            <IconSparkles size={14} />
          </span>
          <span className="reasons-ai-copy">
            <strong>
              ИИ разметил {classifiedCount} из {stops.length}
            </strong>
            <span>
              {pendingCount > 0
                ? `${decidedCount} подтверждено · ${pendingCount} ${
                    pendingCount === 1 ? 'ждёт' : 'ждут'
                  } мастера`
                : 'все причины подтверждены'}
            </span>
          </span>
          <span className="reasons-ai-track" aria-hidden="true">
            <span style={{ width: `${(decidedCount / stops.length) * 100}%` }} />
          </span>
        </div>
      )}

      <div className="panel-note">
        <IconInfo size={14} />
        <span>
          Минуты пересчитываются после решения мастера. Простой и OEE при этом не меняются.
        </span>
      </div>
    </section>
  )
}
