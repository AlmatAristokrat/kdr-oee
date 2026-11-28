import type { LiveMetrics, ShiftSummary } from '../api'
import { fmtInt, fmtPct } from '../format'
import { IconAlert, IconCheck, IconGauge, IconX } from './icons'

type Props = {
  summary: ShiftSummary
  live: LiveMetrics | null
}

export function KpiStrip({ summary, live }: Props) {
  const plan = summary.target_good
  const produced = live?.produced ?? summary.produced
  const good = summary.good
  const fact = good ?? produced
  const estimate = good === null && produced !== null
  const planProgress = fact === null ? 0 : Math.min(100, (fact / plan) * 100)
  const shortfall =
    summary.shortfall ?? (produced === null ? null : Math.max(0, plan - produced))
  const shortfallEstimate = summary.shortfall === null && produced !== null
  const rejected = summary.rejected
  const rejectionRate =
    rejected !== null && produced !== null && produced > 0 ? (rejected / produced) * 100 : null

  return (
    <section className="kpi-grid" aria-label="План и факт смены">
      <article className="kpi-card kpi-plan">
        <div className="kpi-head">
          <span>План</span>
          <IconGauge size={16} />
        </div>
        <div className="kpi-value">
          {fmtInt(plan)}
          <small>шт</small>
        </div>
        <div className="kpi-foot">
          годных изделий
          <span className="kpi-foot-divider" />
          макс. {fmtInt(summary.theoretical_max)}
        </div>
        <div className="kpi-bar" aria-hidden="true">
          <span style={{ width: `${planProgress}%` }} />
        </div>
        <span className="kpi-progress-label">{fmtPct(planProgress)} плана</span>
      </article>

      <article className="kpi-card kpi-fact">
        <div className="kpi-head">
          <span>Факт</span>
          <IconCheck size={16} />
        </div>
        <div className="kpi-value">
          {fmtInt(fact)}
          <small>шт</small>
        </div>
        <div className="kpi-foot">
          {estimate ? 'по циклам · годные после ОТК' : `выпущено ${fmtInt(produced)} шт`}
        </div>
        <div className="kpi-spark" aria-hidden="true">
          <span style={{ width: `${planProgress}%` }} />
        </div>
        <span className="kpi-progress-label">
          {estimate ? 'оценка' : `${fmtPct(planProgress)} от плана`}
        </span>
      </article>

      <article className="kpi-card kpi-shortfall">
        <div className="kpi-head">
          <span>Недовыпуск</span>
          <IconAlert size={16} />
        </div>
        <div className="kpi-value">
          {fmtInt(shortfall)}
          <small>шт</small>
        </div>
        <div className="kpi-foot">
          {shortfallEstimate ? 'оценка сверху по циклам' : 'до плана годных'}
        </div>
        <div className="kpi-accent-line" aria-hidden="true" />
        <span className="kpi-progress-label">
          {shortfall !== null && plan > 0 ? `−${fmtPct((shortfall / plan) * 100)} к плану` : '—'}
        </span>
      </article>

      <article className="kpi-card kpi-rejected">
        <div className="kpi-head">
          <span>Брак</span>
          <IconX size={16} />
        </div>
        <div className="kpi-value">
          {fmtInt(rejected)}
          <small>шт</small>
        </div>
        <div className="kpi-foot">
          {rejected === null ? 'ОТК ещё не закрыл смену' : `из ${fmtInt(produced)} выпущенных`}
        </div>
        <div className="kpi-accent-line" aria-hidden="true" />
        <span className="kpi-progress-label">
          {rejectionRate === null ? 'нет сводки качества' : `${fmtPct(rejectionRate)} выпуска`}
        </span>
      </article>
    </section>
  )
}
