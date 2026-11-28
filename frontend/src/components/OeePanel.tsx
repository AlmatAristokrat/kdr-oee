import { useEffect, useId, useRef, useState } from 'react'
import type { LiveMetrics, ShiftSummary } from '../api'
import { fmtInt, fmtNum, fmtPct } from '../format'
import { IconArrowRight, IconInfo, IconX } from './icons'

type PanelProps = {
  summary: ShiftSummary
  live: LiveMetrics | null
}

const polar = (cx: number, cy: number, radius: number, angle: number) => {
  const radians = ((angle - 90) * Math.PI) / 180
  return {
    x: cx + radius * Math.cos(radians),
    y: cy + radius * Math.sin(radians),
  }
}

const arc = (cx: number, cy: number, radius: number, start: number, end: number) => {
  const from = polar(cx, cy, radius, start)
  const to = polar(cx, cy, radius, end)
  const largeArc = end - start <= 180 ? 0 : 1
  return `M ${from.x} ${from.y} A ${radius} ${radius} 0 ${largeArc} 1 ${to.x} ${to.y}`
}

function Gauge({ value, plannedMin }: { value: number | null; plannedMin: number }) {
  const gradientId = useId()
  const glowId = useId()
  const pct = value === null ? 0 : Math.max(0, Math.min(100, value))
  const ticks = Array.from({ length: 21 }, (_, index) => {
    const angle = -130 + (index / 20) * 260
    const outer = polar(110, 110, 101, angle)
    const inner = polar(110, 110, 96, angle)
    return { angle, outer, inner, active: value !== null && (index / 20) * 100 <= pct + 0.001 }
  })

  return (
    <div className="gauge-wrap">
      <div className="gauge-halo" aria-hidden="true" />
      <svg className="gauge" viewBox="0 0 220 220" role="img" aria-label={`OEE ${fmtPct(value)}`}>
        <defs>
          <linearGradient id={gradientId} x1="20" y1="190" x2="200" y2="30" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#a43b05" />
            <stop offset="46%" stopColor="#db6108" />
            <stop offset="100%" stopColor="#f2a42a" />
          </linearGradient>
          <filter id={glowId} x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {ticks.map((tick) => (
          <line
            key={tick.angle}
            x1={tick.inner.x}
            y1={tick.inner.y}
            x2={tick.outer.x}
            y2={tick.outer.y}
            className={tick.active ? 'gauge-tick is-active' : 'gauge-tick'}
          />
        ))}

        <path d={arc(110, 110, 86, -130, 130)} className="gauge-track" pathLength={100} />
        {value !== null && pct > 0 && (
          <path
            d={arc(110, 110, 86, -130, 130)}
            className="gauge-value"
            pathLength={100}
            stroke={`url(#${gradientId})`}
            filter={`url(#${glowId})`}
            strokeDasharray={`${pct} 100`}
          />
        )}
        <path d={arc(110, 110, 71, -130, 130)} className="gauge-inner-track" pathLength={100} />
        {value !== null && pct > 0 && (
          <path
            d={arc(110, 110, 71, -130, 130)}
            className="gauge-inner-value"
            pathLength={100}
            strokeDasharray={`${pct} 100`}
          />
        )}
      </svg>

      <div className="gauge-center">
        <span className="gauge-label">OEE</span>
        <div className="gauge-number">
          {value === null ? '—' : fmtNum(value, 1)}
          {value !== null && <span className="gauge-pct">%</span>}
        </div>
        <span className="gauge-formula">A × P × Q</span>
      </div>

      <div className="gauge-bottom">
        <span>
          <strong>{fmtPct(value === null ? null : 100 - value)}</strong> потерь
        </span>
        <span className="gauge-bottom-divider" />
        <span>
          <strong>{fmtNum(plannedMin)}</strong> мин плановых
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

export function OeePanel({ summary, live }: PanelProps) {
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
        ? `${fmtNum(runMin)} / ${fmtNum(runMin + downtimeMin)} мин`
        : `${fmtNum(summary.run_min)} / ${fmtNum(summary.observed_planned_min)} мин`,
      hint: liveActive ? 'время работы / наблюдаемое' : 'время работы / плановое',
      color: '#7fa6b8',
    },
    {
      key: 'performance',
      label: 'Производительность',
      value: summary.performance_pct,
      formula: `${fmtInt(summary.inputs.ideal_time_s?.value ?? null)} / ${fmtInt(
        summary.inputs.run_time_s?.value ?? null,
      )} с`,
      hint: 'идеальное время / время работы',
      color: '#f2a42a',
    },
    {
      key: 'quality',
      label: 'Качество',
      value: summary.quality_pct,
      formula: `${fmtInt(summary.good)} / ${fmtInt(summary.produced)} шт`,
      hint: 'годные / выпуск',
      color: '#7fa47f',
    },
  ]

  return (
    <section className="panel oee-panel">
      <div className="panel-head">
        <div>
          <span className="eyebrow">Эффективность оборудования</span>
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
          Как посчитано
          <IconArrowRight size={15} />
        </button>
      </div>

      <div className="oee-content">
        <div className="oee-gauge-column">
          <Gauge value={summary.oee_pct} plannedMin={summary.observed_planned_min} />
          <div className="machine-spec">
            <span className="machine-spec-icon" aria-hidden="true" />
            <span>
              <strong>{summary.machine_id}</strong>
              цикл {fmtNum(summary.inputs.ideal_cycle_s?.value ?? null, 0)} с ·{' '}
              {fmtInt(summary.inputs.active_cavities?.value ?? null)} гнезда
            </span>
          </div>
        </div>

        <div className="oee-components">
          <div className="oee-summary-strip">
            <div>
              <span>Работа</span>
              <strong>{fmtNum(runMin)} мин</strong>
            </div>
            <div>
              <span>Простой</span>
              <strong className="text-rust">{fmtNum(downtimeMin)} мин</strong>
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
