import { useEffect, useRef, useState } from 'react'
import type { LiveMetrics, ShiftSummary, SlowCycles } from '../api'
import { fmtInt, fmtNum, fmtPct, fmtTime, plural } from '../format'
import { IconArrowRight, IconInfo, IconX } from './icons'

type PanelProps = {
  summary: ShiftSummary
  live: LiveMetrics | null
  slowCycles: SlowCycles | null
}

function Gauge({
  value,
  plannedMin,
  partial,
}: {
  value: number | null
  plannedMin: number
  partial: boolean
}) {
  const pct = value === null ? 0 : Math.max(0, Math.min(100, value))

  return (
    <div className="gauge-block">
      <div className="gauge-wrap">
        <svg className="gauge" viewBox="0 0 200 200" role="img" aria-label={`OEE ${fmtPct(value)}`}>
          <circle cx="100" cy="100" r="82" className="gauge-track" pathLength={100} />
          {value !== null && pct > 0 && (
            <circle
              cx="100"
              cy="100"
              r="82"
              className="gauge-value"
              pathLength={100}
              strokeDasharray={`${pct} 100`}
              transform="rotate(-90 100 100)"
            />
          )}
        </svg>

        <div className="gauge-center">
          <span className="gauge-label">OEE</span>
          <div className="gauge-number">
            {value === null ? '—' : fmtNum(value, 1)}
            {value !== null && <span className="gauge-pct">%</span>}
          </div>
          <span className="gauge-formula">
            A × P × Q
            {partial && ' · оценка'}
          </span>
        </div>
      </div>

      {/* Подпись в обычном потоке: абсолютная позиция внутри 184-пиксельного квадрата
          налезала на кольцо, а при переносе строк — на 19 px. */}
      <div className="gauge-bottom">
        <span>
          <strong>{fmtPct(value === null ? null : 100 - value)}</strong> потерь
        </span>
        <span className="gauge-bottom-divider" />
        <span>
          <strong>{fmtInt(plannedMin)}</strong> мин плановых
        </span>
      </div>
    </div>
  )
}

function CalculationDialog({
  summary,
  open,
  onClose,
}: {
  summary: ShiftSummary
  open: boolean
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return (
    <dialog
      ref={ref}
      className="calc-dialog"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose()
      }}
    >
      <div className="calc-sheet">
        <header className="sheet-head">
          <div>
            <span className="eyebrow">Прозрачный расчёт</span>
            <h2>Как получился OEE</h2>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Закрыть расчёт">
            <IconX size={18} />
          </button>
        </header>

        <div className="calc-formula">
          <span>OEE</span>
          <span className="calc-equals">=</span>
          <span>Доступность</span>
          <span className="calc-times">×</span>
          <span>Производительность</span>
          <span className="calc-times">×</span>
          <span>Качество</span>
          <strong>{fmtPct(summary.oee_pct, 2)}</strong>
        </div>

        <ol className="calc-lines">
          {summary.calculation.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ol>

        <div className="calc-inputs">
          <h3>Исходные величины</h3>
          <div className="calc-input-grid">
            {Object.entries(summary.inputs).map(([key, input]) => (
              <div className="calc-input" key={key}>
                <span>{input.label}</span>
                <strong>
                  {input.value === null
                    ? '—'
                    : Number.isInteger(input.value)
                      ? fmtInt(input.value)
                      : fmtNum(input.value, 2)}{' '}
                  <small>{input.unit}</small>
                </strong>
              </div>
            ))}
          </div>
        </div>

        <p className="calc-note">
          <IconInfo size={15} />
          В API доли хранятся без округления, проценты округляются только при выводе.
        </p>
      </div>
    </dialog>
  )
}

export function OeePanel({ summary, live, slowCycles }: PanelProps) {
  const [calcOpen, setCalcOpen] = useState(false)
  const liveActive = live !== null && (live.current_state !== null || summary.good === null)
  const runMin = live?.run_min ?? summary.run_min
  const downtimeMin = live?.downtime_min ?? summary.downtime_min
  const stopsCount = live?.stops_count ?? summary.stops_count
  const liveAvailability =
    live?.availability_so_far !== null && live?.availability_so_far !== undefined
      ? live.availability_so_far * 100
      : summary.availability_pct
  const shortfallEstimate =
    summary.shortfall ??
    (summary.good === null && live ? Math.max(0, summary.target_good - live.produced) : null)
  const components = [
    {
      key: 'availability',
      label: 'Доступность',
      value: liveActive ? liveAvailability : summary.availability_pct,
      formula: liveActive
        ? `${fmtInt(Math.round(runMin))} / ${fmtInt(Math.round(runMin + downtimeMin))} мин`
        : `${fmtInt(Math.round(summary.run_min))} / ${fmtInt(Math.round(summary.observed_planned_min))} мин`,
      hint: liveActive ? 'время работы / наблюдаемое' : 'время работы / плановое',
      color: '#1c6b47',
    },
    {
      key: 'performance',
      label: 'Производительность',
      value: summary.performance_pct,
      formula: `${fmtInt(summary.inputs.ideal_time_s?.value ?? null)} / ${fmtInt(
        summary.inputs.run_time_s?.value ?? null,
      )} с`,
      hint: 'идеальное время / время работы',
      color: '#1c6b47',
    },
    {
      key: 'quality',
      label: 'Качество',
      value: summary.quality_pct,
      formula: `${fmtInt(summary.good)} / ${fmtInt(summary.produced)} шт`,
      hint: 'годные / выпуск',
      color: '#1c6b47',
    },
  ]

  return (
    <section className="panel oee-panel">
      <div className="panel-head">
        <div>
          <span className="eyebrow">Эффективность</span>
          <h2>OEE смены</h2>
        </div>
        <button
          type="button"
          className="ghost-button"
          onClick={() => setCalcOpen(true)}
          disabled={summary.oee === null}
          title={
            summary.oee === null
              ? 'OEE появится после сводки ОТК за смену'
              : 'Показать формулы и исходные величины'
          }
        >
          Расчёт
          <IconArrowRight size={14} />
        </button>
      </div>

      <div className="oee-content">
        <div className="oee-gauge-column">
          <Gauge
            value={summary.oee_pct}
            plannedMin={summary.observed_planned_min}
            partial={!summary.data_complete}
          />
          {summary.oee_pct !== null && (
            <p className="gauge-benchmark">
              <span>
                <strong>
                  {fmtInt(Math.round((summary.oee_pct / 100) * summary.observed_planned_min))}
                </strong>{' '}
                из {fmtInt(Math.round(summary.observed_planned_min))} мин полезной работы
              </span>
              <span className="gauge-benchmark-scale">
                типичный завод ≈ 60 % · мировой класс 85 %
              </span>
            </p>
          )}
        </div>

        <div className="oee-components">
          <div className="oee-summary-strip">
            <div>
              <span>Работа</span>
              <strong>{fmtInt(Math.round(runMin))} мин</strong>
            </div>
            <div>
              <span>Простой</span>
              <strong className="text-rust">{fmtInt(Math.round(downtimeMin))} мин</strong>
            </div>
            <div>
              <span>Остановки</span>
              <strong>{stopsCount}</strong>
            </div>
          </div>

          <div className="components-list">
            {components.map((component) => (
              <div className="component-row" key={component.key}>
                <div className="component-line">
                  <span className="component-label">{component.label}</span>
                  <span className="component-value" style={{ color: component.color }}>
                    {fmtPct(component.value, 2)}
                  </span>
                </div>
                <div className="component-track">
                  <span
                    className="component-fill"
                    style={{
                      width: `${Math.max(0, Math.min(100, component.value ?? 0))}%`,
                      background: component.color,
                    }}
                  />
                </div>
                <div className="component-meta">
                  <span className="mono">{component.formula}</span>
                  <span>{component.hint}</span>
                </div>
              </div>
            ))}
          </div>

          {slowCycles && slowCycles.slow_cycles_count > 0 && (
            <details className="slow-cycles">
              <summary>
                <span className="slow-cycles-title">Замедленные циклы</span>
                <span className="slow-cycles-figures">
                  {fmtInt(slowCycles.slow_cycles_count)} из {fmtInt(slowCycles.cycles_total)}{' '}
                  {plural(slowCycles.cycles_total, 'цикл', 'цикла', 'циклов')}
                  <span className="slow-cycles-dot" />
                  −{fmtNum(slowCycles.lost_seconds / 60, 1)} мин
                  <span className="slow-cycles-dot" />≈
                  {fmtInt(Math.round(slowCycles.lost_pieces_equiv))} шт
                </span>
              </summary>
              <p>
                Цикл медленнее порога {fmtNum(slowCycles.threshold_s, 0)} с (идеальный{' '}
                {fmtNum(slowCycles.ideal_cycle_s, 0)} с × {fmtNum(slowCycles.ratio, 1)}). Это
                объясняет потерю производительности.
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
            </details>
          )}

          <div className="oee-footnote">
            <IconInfo size={14} />
            <span>
              Недовыпуск {fmtInt(shortfallEstimate)} шт при плане {fmtInt(summary.target_good)}
              {summary.shortfall === null && live ? ' (оценка по циклам)' : ''}. Категория причины
              меняет минуты по причинам, но не OEE.
            </span>
          </div>
        </div>
      </div>

      <CalculationDialog summary={summary} open={calcOpen} onClose={() => setCalcOpen(false)} />
    </section>
  )
}
