// Фикстуры по реальным типам из src/api/gen. Значения S01 — эталон кейса:
// план 1500 годных, выпуск 1440, брак 72, годные 1368, недовыпуск 132, максимум 1800,
// доступность 88,89 %, производительность 90 %, качество 95 %, OEE 76 %, простои 30 и 20 мин.
import type {
  DecisionResponse,
  ImportResult,
  ImportSource,
  LiveMetrics,
  ShiftListItem,
  ShiftSummary,
  SlowCycles,
  StopCard,
  StopCategory,
  StopListItem,
  Timeline,
} from '../api'

export const SHIFT_ID = 'S01'
export const MACHINE_ID = 'TPA-01'
export const PRODUCT = 'Корпус'
export const SHIFT_START = '2026-11-01T08:00:00+05:00'
export const SHIFT_END = '2026-11-01T16:00:00+05:00'
export const DECIDED_AT = '2026-11-28T18:10:03+05:00'

export const shiftSummary = (overrides: Partial<ShiftSummary> = {}): ShiftSummary => ({
  machine_id: MACHINE_ID,
  shift_id: SHIFT_ID,
  product: PRODUCT,
  start: SHIFT_START,
  end: SHIFT_END,
  target_good: 1500,
  good: 1368,
  produced: 1440,
  rejected: 72,
  shortfall: 132,
  theoretical_max: 1800,
  lost_pieces_downtime: 200,
  quality_scope: 'whole_shift',
  shift_duration_min: 480,
  break_min: 30,
  planned_min: 450,
  observed_planned_min: 450,
  downtime_min: 50,
  run_min: 400,
  availability: 0.8888888888888888,
  performance: 0.9,
  quality: 0.95,
  oee: 0.7599999999999999,
  availability_pct: 88.89,
  performance_pct: 90,
  quality_pct: 95,
  oee_pct: 76,
  stops_count: 2,
  minutes_by_reason: {
    поломка: 30,
    переналадка: 0,
    'ожидание сырья': 20,
    иное: 0,
  },
  unclassified_min: 0,
  coverage_pct: 100,
  no_signal_min: 0,
  data_complete: true,
  cycles_produced: 1440,
  cycles_match_quality: true,
  inputs: {
    planned_seconds: {
      value: 27000,
      unit: 'с',
      label: 'Плановое время (перерыв уже вычтен)',
    },
    no_signal_s: { value: 0, unit: 'с', label: 'Нет связи (исключено из расчёта)' },
    observed_planned_s: {
      value: 27000,
      unit: 'с',
      label: 'Наблюдаемое плановое время = плановое − нет связи',
    },
    downtime_s: { value: 3000, unit: 'с', label: 'Простои STOP' },
    run_time_s: { value: 24000, unit: 'с', label: 'Время работы = плановое − простои' },
    ideal_cycle_s: { value: 30, unit: 'с', label: 'Идеальный цикл' },
    active_cavities: { value: 2, unit: 'шт', label: 'Активные гнёзда' },
    ideal_time_per_piece_s: {
      value: 15,
      unit: 'с/шт',
      label: 'Идеальное время на изделие = цикл / гнёзда',
    },
    ideal_time_s: { value: 21600, unit: 'с', label: 'Идеальное время на весь выпуск' },
    produced: { value: 1440, unit: 'шт', label: 'Выпуск всего' },
    rejected: { value: 72, unit: 'шт', label: 'Брак' },
    lost_pieces_downtime: { value: 200, unit: 'шт', label: 'Потери выпуска из-за простоев' },
    good: { value: 1368, unit: 'шт', label: 'Годные = выпуск − брак' },
  },
  calculation: [
    'Плановое время: 27000 с = 450 мин (смена 480 мин − перерыв 30 мин)',
    'Время работы: 450 − 50 = 400 мин',
    'Доступность = 400 / 450 = 88,89 %',
    'Производительность = 15 с/шт × 1440 шт / 24000 с = 21600 / 24000 = 90,00 %',
    'Качество = 1368 / 1440 = 95,00 %',
    'OEE = 0,8889 × 0,9000 × 0,9500 = 76,00 %',
    'Теоретический максимум = 27000 с / 15 с/шт = 1800 шт',
    'Недовыпуск = max(0, 1500 − 1368) = 132 шт',
  ],
  ...overrides,
})

/** Неполная смена: 100 мин без связи, поэтому оценка идёт по наблюдаемым 350 из 450 мин. */
export const incompleteSummary = (overrides: Partial<ShiftSummary> = {}): ShiftSummary =>
  shiftSummary({
    data_complete: false,
    coverage_pct: 77.78,
    no_signal_min: 100,
    observed_planned_min: 350,
    ...overrides,
  })

/** План выполнен: годных ровно столько, сколько просил план, недовыпуска нет. */
export const fulfilledSummary = (overrides: Partial<ShiftSummary> = {}): ShiftSummary =>
  shiftSummary({
    good: 1500,
    produced: 1560,
    rejected: 60,
    shortfall: 0,
    lost_pieces_downtime: 0,
    minutes_by_reason: { поломка: 0, переналадка: 0, 'ожидание сырья': 20, иное: 0 },
    downtime_min: 20,
    stops_count: 1,
    ...overrides,
  })

export const shiftList = (overrides: Partial<ShiftListItem> = {}): ShiftListItem[] => [
  {
    shift_id: SHIFT_ID,
    machine_id: MACHINE_ID,
    product: PRODUCT,
    start: SHIFT_START,
    end: SHIFT_END,
    oee: 0.76,
    oee_pct: 76,
    data_complete: true,
    coverage_pct: 100,
    ...overrides,
  },
]

export const timeline = (overrides: Partial<Timeline> = {}): Timeline => ({
  machine_id: MACHINE_ID,
  shift_id: SHIFT_ID,
  start: SHIFT_START,
  end: SHIFT_END,
  intervals: [
    { record_id: 'S01-R0', state: 'RUN', start: '2026-11-01T08:00:00+05:00', end: '2026-11-01T09:40:00+05:00', duration_min: 100 },
    { record_id: 'S01-D0', state: 'STOP', start: '2026-11-01T09:40:00+05:00', end: '2026-11-01T10:10:00+05:00', duration_min: 30 },
    { record_id: 'S01-R1', state: 'RUN', start: '2026-11-01T10:10:00+05:00', end: '2026-11-01T11:50:00+05:00', duration_min: 100 },
    { record_id: 'S01-B', state: 'BREAK', start: '2026-11-01T11:50:00+05:00', end: '2026-11-01T12:20:00+05:00', duration_min: 30 },
    { record_id: 'S01-R2', state: 'RUN', start: '2026-11-01T12:20:00+05:00', end: '2026-11-01T14:00:00+05:00', duration_min: 100 },
    { record_id: 'S01-D2', state: 'STOP', start: '2026-11-01T14:00:00+05:00', end: '2026-11-01T14:20:00+05:00', duration_min: 20 },
    { record_id: 'S01-R3', state: 'RUN', start: '2026-11-01T14:20:00+05:00', end: '2026-11-01T16:00:00+05:00', duration_min: 100 },
  ],
  messages: [
    { record_id: 'S01-A0', time: '2026-11-01T09:40:07+05:00', text: 'Зафиксировано падение давления в контуре' },
    { record_id: 'S01-A2', time: '2026-11-01T14:00:07+05:00', text: 'Нижний уровень в бункере' },
  ],
  notes: [
    { record_id: 'S01-N0', start: '2026-11-01T09:41:00+05:00', end: '2026-11-01T10:10:00+05:00', text: 'Устранили течь, после проверки запустились.' },
    { record_id: 'S01-N2', start: '2026-11-01T14:01:00+05:00', end: '2026-11-01T14:20:00+05:00', text: 'Гранулу подвезли только к концу остановки.' },
  ],
  ...overrides,
})

export const stops = (overrides: Partial<StopListItem>[] = []): StopListItem[] => [
  {
    record_id: 'S01-D0',
    start: '2026-11-01T09:40:00+05:00',
    end: '2026-11-01T10:10:00+05:00',
    duration_min: 30,
    ai_category: 'поломка',
    final_category: 'поломка',
    decided_by_master: false,
    needs_clarification: false,
    ...overrides[0],
  },
  {
    record_id: 'S01-D2',
    start: '2026-11-01T14:00:00+05:00',
    end: '2026-11-01T14:20:00+05:00',
    duration_min: 20,
    ai_category: 'ожидание сырья',
    final_category: 'ожидание сырья',
    decided_by_master: false,
    needs_clarification: false,
    ...overrides[1],
  },
]

export const slowCycles = (overrides: Partial<SlowCycles> = {}): SlowCycles => ({
  shift_id: SHIFT_ID,
  ideal_cycle_s: 30,
  ratio: 1.2,
  threshold_s: 36,
  cycles_total: 720,
  slow_cycles_count: 240,
  lost_seconds: 2400,
  lost_pieces_equiv: 160,
  performance_loss_s: 2400,
  periods: [
    {
      from_cycle: 88,
      to_cycle: 147,
      start: '2026-11-01T08:43:30+05:00',
      end: '2026-11-01T09:23:30+05:00',
      cycles: 60,
      avg_duration_s: 40,
      lost_s: 600,
    },
  ],
  items: [
    { cycle_no: 88, end: '2026-11-01T08:44:10+05:00', duration_s: 40, excess_s: 10 },
  ],
  ...overrides,
})

/** Карточка остановки S01-D0: две исходные записи (станок и мастер), вывод ИИ. */
export const stopCard = (recordId = 'S01-D0', overrides: Partial<StopCard> = {}): StopCard => {
  const isFirst = recordId === 'S01-D0'
  return {
    record_id: recordId,
    machine_id: MACHINE_ID,
    shift_id: SHIFT_ID,
    start: isFirst ? '2026-11-01T09:40:00+05:00' : '2026-11-01T14:00:00+05:00',
    end: isFirst ? '2026-11-01T10:10:00+05:00' : '2026-11-01T14:20:00+05:00',
    duration_s: isFirst ? 1800 : 1200,
    duration_min: isFirst ? 30 : 20,
    machine_message: isFirst
      ? {
          record_id: 'S01-A0',
          time: '2026-11-01T09:40:07+05:00',
          text: 'Зафиксировано падение давления в контуре',
        }
      : {
          record_id: 'S01-A2',
          time: '2026-11-01T14:00:07+05:00',
          text: 'Нижний уровень в бункере',
        },
    extra_messages: [],
    master_note: isFirst
      ? {
          record_id: 'S01-N0',
          start: '2026-11-01T09:41:00+05:00',
          end: '2026-11-01T10:10:00+05:00',
          text: 'Устранили течь, после проверки запустились.',
          overlap_min: 29,
          author: null,
          source: 'import',
        }
      : {
          record_id: 'S01-N2',
          start: '2026-11-01T14:01:00+05:00',
          end: '2026-11-01T14:20:00+05:00',
          text: 'Гранулу подвезли только к концу остановки.',
          overlap_min: 19,
          author: null,
          source: 'import',
        },
    ai: {
      category: isFirst ? 'поломка' : 'ожидание сырья',
      confidence: 0.93,
      explanation: isFirst
        ? 'Станок сообщил о падении давления в контуре (S01-A0), мастер устранял течь (S01-N0) — это неисправность оборудования.'
        : 'Станок сообщил о нижнем уровне в бункере (S01-A2), мастер ждал гранулу (S01-N2) — это ожидание сырья.',
      evidence_ids: isFirst ? ['S01-A0', 'S01-N0'] : ['S01-A2', 'S01-N2'],
      needs_clarification: false,
      clarification_question: null,
      source: 'llm',
      model: 'claude-opus-5-5',
      classified_at: '2026-11-28T18:02:11+05:00',
    },
    master_decision: null,
    decision_history: [],
    final_category: isFirst ? 'поломка' : 'ожидание сырья',
    categories: ['поломка', 'переналадка', 'ожидание сырья', 'иное'],
    ...overrides,
  }
}

const baseMinutes: Record<StopCategory, number> = {
  поломка: 30,
  переналадка: 0,
  'ожидание сырья': 20,
  иное: 0,
}

/** Ответ на решение мастера: меняются только минуты по причинам, простой и OEE те же. */
export const decisionResponse = (
  recordId: string,
  decision: { category: StopCategory; comment?: string; author?: string },
): DecisionResponse => {
  const card = stopCard(recordId)
  const author = decision.author?.trim() || 'мастер'
  const minutes = { ...baseMinutes }
  const before = card.final_category
  if (before) minutes[before] -= card.duration_min
  minutes[decision.category] += card.duration_min
  const masterDecision = {
    category: decision.category,
    comment: decision.comment?.trim() || null,
    author,
    decided_at: DECIDED_AT,
  }
  return {
    stop: {
      ...card,
      final_category: decision.category,
      master_decision: masterDecision,
      decision_history: [masterDecision],
    },
    shift: {
      shift_id: SHIFT_ID,
      downtime_min: 50,
      oee: 0.76,
      oee_pct: 76,
      minutes_by_reason: minutes,
      unclassified_min: 0,
    },
  }
}

/** Ответ на заметку со экрана: сервер привязывает её к интервалу STOP и переклассифицирует. */
export const noteResponse = (recordId: string, text: string, author?: string): StopCard => {
  const card = stopCard(recordId)
  return {
    ...card,
    master_note: {
      record_id: `${recordId}-MN1`,
      start: card.start,
      end: card.end ?? card.start,
      text,
      overlap_min: card.duration_min,
      author: author?.trim() || 'мастер',
      source: 'screen',
    },
  }
}

export const liveMetrics = (overrides: Partial<LiveMetrics> = {}): LiveMetrics => ({
  machine_id: MACHINE_ID,
  shift_id: SHIFT_ID,
  as_of: '2026-11-01T10:10:00+05:00',
  current_state: 'RUN',
  current_state_since: '2026-11-01T10:10:00+05:00',
  current_record_id: 'S01-R1',
  run_min: 130,
  downtime_min: 30,
  no_signal_min: 0,
  produced: 700,
  cycles_count: 350,
  stops_count: 1,
  availability_so_far: 0.8125,
  ...overrides,
})

export const importSources = (): ImportSource[] => [
  {
    path: 'data/seed/S01',
    shift_ids: [SHIFT_ID],
    machine_ids: [MACHINE_ID],
    has_cycles: true,
  },
]

export const importResult = (): ImportResult => ({
  source: 'data/seed/S01',
  shifts: [SHIFT_ID],
  files: {
    'states.csv': { rows: 7, inserted: 7, updated: 0 },
    'cycles.csv': { rows: 720, inserted: 720, updated: 0 },
    'quality.csv': { rows: 1, inserted: 1, updated: 0 },
  },
  classification: { classified: 2, cached: 0, stops_total: 2, by_source: { llm: 2 } },
  warnings: [],
})
