import { useEffect, useRef, useState } from 'react'
import type { LiveMetrics, ShiftSummary } from '../api'
import { fmtInt, fmtNum, fmtPct } from '../format'
import { IconArrowRight, IconInfo, IconX } from './icons'

type Props = {
  summary: ShiftSummary
  live: LiveMetrics | null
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
            {value === null ? '—' : fmtNum(value, 2)}
            {value !== null && <span className="gauge-pct">%</span>}
          </div>
          <span className="gauge-formula">
            A × P × Q
            {partial && ' · оценка'}
          </span>
        </div>
      </div>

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
  const openerRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) {
      openerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      dialog.showModal()
      dialog.querySelector<HTMLElement>('.sheet-head .icon-button')?.focus()
    }
    if (!open && dialog.open) dialog.close()
  }, [open])

  const close = () => {
    const opener = openerRef.current
    onClose()
    if (opener?.isConnected) window.requestAnimationFrame(() => opener.focus())
  }

  return (
    <dialog
      ref={ref}
      className="calc-dialog"
      aria-labelledby="calc-dialog-title"
      onClose={close}
      onClick={(event) => {
        if (event.target === ref.current) close()
      }}
    >
      <div className="calc-sheet">
        <header className="sheet-head">
          <div>
            <span className="eyebrow">Прозрачный расчёт</span>
            <h2 id="calc-dialog-title">Как получился OEE</h2>
          </div>
          <button type="button" className="icon-button" onClick={close} aria-label="Закрыть расчёт">
            <IconX size={18} />
          </button>
        </header>

        <div className="calc-oee">
          <div className="calc-oee-gauge">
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

export function OeeSummary({ summary, live }: Props) {
  const [calcOpen, setCalcOpen] = useState(false)
  const liveActive = live !== null && (live.current_state !== null || summary.good === null)
  const runMin = live?.run_min ?? summary.run_min
  const downtimeMin = live?.downtime_min ?? summary.downtime_min
  const liveAvailability =
    live?.availability_so_far !== null && live?.availability_so_far !== undefined
      ? live.availability_so_far * 100
      : summary.availability_pct

  const components = [
    {
      key: 'availability',
      label: 'Доступность',
      value: liveActive ? liveAvailability : summary.availability_pct,
      formula: liveActive
        ? `${fmtInt(Math.round(runMin))} / ${fmtInt(Math.round(runMin + downtimeMin))} мин`
        : `${fmtInt(Math.round(summary.run_min))} / ${fmtInt(Math.round(summary.observed_planned_min))} мин`,
    },
    {
      key: 'performance',
      label: 'Производительность',
      value: summary.performance_pct,
      formula: `${fmtInt(summary.inputs.ideal_time_s?.value ?? null)} / ${fmtInt(
        summary.inputs.run_time_s?.value ?? null,
      )} с`,
    },
    {
      key: 'quality',
      label: 'Качество',
      value: summary.quality_pct,
      formula: `${fmtInt(summary.good)} / ${fmtInt(summary.produced)} шт`,
    },
  ]

  return (
    <section className="oee-summary" aria-label="Составляющие OEE">
      <ul className="oee-summary-list">
        {components.map((component) => (
          <li className="oee-summary-item" key={component.key}>
            <span className="oee-summary-label">{component.label}</span>
            <strong className="oee-summary-value">{fmtPct(component.value, 2)}</strong>
            <span className="oee-summary-formula mono">{component.formula}</span>
          </li>
        ))}
      </ul>
      <button
        type="button"
        className="ghost-button oee-summary-calc"
        onClick={() => setCalcOpen(true)}
        disabled={summary.oee === null}
        aria-label="Расчёт OEE: формулы и исходные величины"
        title={
          summary.oee === null
            ? 'OEE появится после сводки ОТК за смену'
            : 'Показать формулы и исходные величины'
        }
      >
        Расчёт
        <IconArrowRight size={14} />
      </button>

      <CalculationDialog summary={summary} open={calcOpen} onClose={() => setCalcOpen(false)} />
    </section>
  )
}
