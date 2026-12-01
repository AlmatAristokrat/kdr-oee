import type { RefObject } from 'react'
import { CATEGORIES, type ShiftSummary, type SlowCycles } from '../api'
import { fmtInt, fmtNum, fmtPct, fmtTime, plural } from '../format'
import { IconArrowRight } from './icons'

type Props = {
  summary: ShiftSummary
  slowCycles: SlowCycles | null
  slowCyclesOpen: boolean
  slowCyclesRef: RefObject<HTMLDivElement | null>
  onShowStops: () => void
  onShowSlowCycles: () => void
}

const minutesText = (minutes: number): string =>
  `${fmtNum(minutes, Number.isInteger(minutes) ? 0 : 1)} мин`

/**
 * Куда ушли изделия: теоретический максимум = годные + брак + потери простоя + потери на
 * циклах. Это потери относительно максимума, а не слагаемые недовыпуска — формулировка
 * не должна намекать, что 200 + 160 дают 132.
 */
export function ProductsLosses({
  summary,
  slowCycles,
  slowCyclesOpen,
  slowCyclesRef,
  onShowStops,
  onShowSlowCycles,
}: Props) {
  const shortfall = summary.shortfall
  const downtimeLost = summary.lost_pieces_downtime
  const slowLost = slowCycles?.lost_pieces_equiv ?? 0

  const losses = [
    { key: 'good', label: 'Годные', pieces: summary.good ?? 0, color: 'var(--run)' },
    { key: 'rejected', label: 'Брак', pieces: summary.rejected ?? 0, color: 'var(--stop)' },
    { key: 'downtime', label: 'Потери простоя', pieces: downtimeLost, color: 'var(--warn)' },
    { key: 'slow', label: 'Медленные циклы', pieces: slowLost, color: 'var(--steel)' },
  ]
  const lossesTotal = losses.reduce((sum, item) => sum + item.pieces, 0)

  // Причины простоя в скобках: только ненулевые минуты, неклассифицированные — своим именем.
  const reasonMinutes = CATEGORIES.map((category) => ({
    label: category,
    minutes: summary.minutes_by_reason[category] ?? 0,
  }))
    .filter((item) => item.minutes > 0)
    .sort((a, b) => b.minutes - a.minutes)
    .map((item) => `${item.label} ${minutesText(item.minutes)}`)
  if (summary.unclassified_min > 0) {
    reasonMinutes.push(`не классифицировано ${minutesText(summary.unclassified_min)}`)
  }

  const lossParts: string[] = []
  if (downtimeLost > 0) {
    lossParts.push(
      `простой — ${fmtInt(Math.round(downtimeLost))} шт${
        reasonMinutes.length > 0 ? ` (${reasonMinutes.join(', ')})` : ''
      }`,
    )
  }
  if (slowLost > 0) {
    lossParts.push(`медленные циклы — ${fmtInt(Math.round(slowLost))} шт`)
  }
  const lossSentence =
    lossParts.length > 0
      ? `Потери относительно максимума: ${lossParts.join(', ')}.`
      : 'Потерь относительно максимума нет.'

  const headline =
    shortfall === null
      ? 'Недовыпуск пока не рассчитан — нет сводки ОТК.'
      : shortfall === 0
        ? 'План выполнен.'
        : `Недовыпуск ${fmtInt(shortfall)} шт.`

  const maximumLabel = summary.data_complete
    ? 'теоретический максимум'
    : `максимум за наблюдаемое время (${fmtInt(
        Math.round(summary.observed_planned_min),
      )} из ${fmtInt(Math.round(summary.planned_min))} мин)`

  return (
    <section className="panel losses-panel" aria-label="Куда ушли изделия">
      <div className="panel-head">
        <div>
          <span className="eyebrow">Изделия</span>
          <h2>Куда ушли изделия</h2>
        </div>
      </div>

      <p className="losses-summary">
        <strong>{headline}</strong> {lossSentence}
      </p>

      {lossesTotal > 0 && (
        <>
          <p className="losses-cap">
            {fmtInt(Math.round(lossesTotal))} шт — {maximumLabel}
          </p>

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
            {losses.map((item) => {
              const disabled = item.pieces === 0
              const clickable = item.key === 'downtime' || item.key === 'slow'
              // Действие доступно только у непустой строки; медленные циклы ещё и при наличии данных.
              const actionDisabled =
                disabled || (item.key === 'slow' && slowCycles === null)
              const rowClass = `reason-row losses-row${item.pieces === 0 ? ' is-empty' : ''}${
                clickable && !actionDisabled ? ' is-action' : ''
              }`
              const content = (
                <>
                  <span className="reason-dot" style={{ background: item.color }} />
                  <span className="reason-name">{item.label}</span>
                  <span className="reason-minutes">
                    {fmtInt(Math.round(item.pieces))}
                    <small>шт</small>
                  </span>
                  <span className="reason-share">
                    {fmtPct((item.pieces / lossesTotal) * 100)}
                  </span>
                </>
              )

              if (item.key === 'downtime') {
                return (
                  <button
                    type="button"
                    key={item.key}
                    className={rowClass}
                    onClick={onShowStops}
                    disabled={disabled}
                    title="Показать остановки в журнале"
                    aria-label="Показать потери простоя в журнале остановок"
                  >
                    {content}
                    {!actionDisabled && (
                      <IconArrowRight className="losses-arrow" size={14} />
                    )}
                  </button>
                )
              }
              if (item.key === 'slow') {
                return (
                  <button
                    type="button"
                    key={item.key}
                    className={rowClass}
                    onClick={onShowSlowCycles}
                    disabled={actionDisabled}
                    aria-expanded={slowCyclesOpen}
                    aria-controls={
                      slowCycles && slowCycles.slow_cycles_count > 0
                        ? 'slow-cycles-panel'
                        : undefined
                    }
                    title="Показать замедленные циклы"
                    aria-label="Показать замедленные циклы"
                  >
                    {content}
                    {!actionDisabled && (
                      <IconArrowRight className="losses-arrow" size={14} />
                    )}
                  </button>
                )
              }
              return (
                <div className={rowClass} key={item.key}>
                  {content}
                </div>
              )
            })}
          </div>
        </>
      )}

      {slowCycles && slowCycles.slow_cycles_count > 0 && slowCyclesOpen && (
        <div className="slow-cycles" id="slow-cycles-panel" ref={slowCyclesRef}>
          <p>
            Цикл медленнее порога {fmtNum(slowCycles.threshold_s, 0)} с (идеальный{' '}
            {fmtNum(slowCycles.ideal_cycle_s, 0)} с × {fmtNum(slowCycles.ratio, 1)}). Это
            объясняет потерю производительности: {fmtInt(slowCycles.slow_cycles_count)} из{' '}
            {fmtInt(slowCycles.cycles_total)}{' '}
            {plural(slowCycles.cycles_total, 'цикл', 'цикла', 'циклов')} · −
            {fmtNum(slowCycles.lost_seconds / 60, 1)} мин · ≈
            {fmtInt(Math.round(slowCycles.lost_pieces_equiv))} шт.
          </p>
          <ul>
            {slowCycles.periods.map((period) => (
              <li key={`${period.from_cycle}-${period.to_cycle}`}>
                <span className="mono">
                  {fmtTime(period.start)}–{fmtTime(period.end)}
                </span>
                <span>
                  циклы {period.from_cycle}–{period.to_cycle} · {period.cycles}{' '}
                  {plural(period.cycles, 'цикл', 'цикла', 'циклов')} · средний{' '}
                  {fmtNum(period.avg_duration_s, 1)} с
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
