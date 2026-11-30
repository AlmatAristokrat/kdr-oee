export type StopCategory = 'поломка' | 'переналадка' | 'ожидание сырья' | 'иное'

export const CATEGORIES: StopCategory[] = [
  'поломка',
  'переналадка',
  'ожидание сырья',
  'иное',
]

export type ShiftListItem = {
  machine_id: string
  shift_id: string
  product: string
  start: string
  end: string
  oee: number | null
  oee_pct: number | null
  data_complete: boolean
  coverage_pct: number
}

export type InputValue = {
  value: number | null
  unit: string
  label: string
}

export type ShiftSummary = {
  machine_id: string
  shift_id: string
  product: string
  start: string
  end: string
  target_good: number
  good: number | null
  produced: number | null
  rejected: number | null
  shortfall: number | null
  theoretical_max: number
  quality_scope: string | null
  shift_duration_min: number
  break_min: number
  planned_min: number
  observed_planned_min: number
  downtime_min: number
  run_min: number
  availability: number | null
  performance: number | null
  quality: number | null
  oee: number | null
  availability_pct: number | null
  performance_pct: number | null
  quality_pct: number | null
  oee_pct: number | null
  stops_count: number
  minutes_by_reason: Record<StopCategory, number>
  unclassified_min: number
  coverage_pct: number
  no_signal_min: number
  data_complete: boolean
  cycles_produced: number | null
  cycles_match_quality: boolean | null
  inputs: Record<string, InputValue>
  calculation: string[]
}

export type TimelineInterval = {
  record_id: string
  state: 'RUN' | 'STOP' | 'BREAK' | 'NO_SIGNAL' | string
  start: string
  end: string | null
  duration_min: number | null
}

export type MachineMessage = {
  record_id: string
  time: string
  text: string
}

export type MasterNote = {
  record_id: string
  start: string
  end: string
  text: string
  overlap_min?: number
}

export type Timeline = {
  machine_id: string
  shift_id: string
  start: string
  end: string
  intervals: TimelineInterval[]
  messages: MachineMessage[]
  notes: MasterNote[]
}

export type StopListItem = {
  record_id: string
  start: string
  end: string | null
  duration_min: number
  ai_category: StopCategory | null
  final_category: StopCategory | null
  decided_by_master: boolean
  needs_clarification: boolean
}

export type AiResult = {
  category: StopCategory
  confidence: number
  explanation: string
  evidence_ids: string[]
  needs_clarification: boolean
  clarification_question: string | null
  source: 'llm' | 'embeddings' | 'rules'
  model: string | null
  classified_at: string
}

export type MasterDecision = {
  category: StopCategory
  comment: string | null
  author: string
  decided_at: string
}

export type StopCard = {
  record_id: string
  machine_id: string
  shift_id: string
  start: string
  end: string | null
  duration_s: number
  duration_min: number
  machine_message: MachineMessage | null
  extra_messages: MachineMessage[]
  master_note: MasterNote | null
  ai: AiResult | null
  master_decision: MasterDecision | null
  decision_history: MasterDecision[]
  final_category: StopCategory | null
  categories: StopCategory[]
}

export type ShiftReasons = {
  shift_id: string
  downtime_min: number
  oee: number | null
  oee_pct: number | null
  minutes_by_reason: Record<StopCategory, number>
  unclassified_min: number
}

export type DecisionResponse = {
  stop: StopCard
  shift: ShiftReasons
}

export type ImportIssue = {
  code: string
  message: string
  file: string | null
  row: number | null
  machine_id: string | null
  shift_id: string | null
}

export type ImportResult = {
  source: string
  shifts: string[]
  files: Record<string, { rows: number; inserted: number; updated: number }>
  classification: {
    stops_total: number
    classified: number
    cached: number
    by_source: Record<string, number>
  } | null
  warnings: ImportIssue[]
}

export type SlowCycles = {
  shift_id: string
  ideal_cycle_s: number
  ratio: number
  threshold_s: number
  cycles_total: number
  slow_cycles_count: number
  lost_seconds: number
  lost_pieces_equiv: number
  performance_loss_s: number | null
  periods: {
    from_cycle: number
    to_cycle: number
    start: string
    end: string
    cycles: number
    avg_duration_s: number
    lost_s: number
  }[]
}

export type LiveMetrics = {
  machine_id: string
  shift_id: string
  as_of: string
  current_state: string | null
  current_record_id: string | null
  current_state_since: string | null
  produced: number
  cycles_count: number
  downtime_min: number
  run_min: number
  no_signal_min: number
  stops_count: number
  availability_so_far: number | null
}

export type LiveEvent = {
  type: 'state' | 'cycle' | 'message' | 'note' | 'quality'
  machine_id: string
  shift_id: string
  time: string
  payload: Record<string, unknown>
}

export type SocketMessage =
  | { type: 'snapshot'; live: LiveMetrics }
  | { type: 'event'; event: LiveEvent; live: LiveMetrics }

const envBase = import.meta.env.VITE_API_URL as string | undefined
const fallbackBase = `${window.location.protocol}//${window.location.hostname}:8000`

// Пустая строка — тот же origin (nginx проксирует /api и /ws), undefined — локальная разработка.
export const API_BASE =
  envBase !== undefined ? envBase.replace(/\/$/, '') : fallbackBase

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  const isFormData = init?.body instanceof FormData
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        ...(init?.body && !isFormData ? { 'Content-Type': 'application/json' } : {}),
        ...init?.headers,
      },
    })
  } catch {
    throw new ApiError('Нет связи с сервером OEE. Проверьте, что бэкенд запущен.', 0)
  }

  if (!response.ok) {
    let detail = `Ошибка запроса (${response.status})`
    try {
      const data = (await response.json()) as { detail?: string }
      if (data.detail) detail = data.detail
    } catch {
      // keep the generic message
    }
    throw new ApiError(detail, response.status)
  }

  return (await response.json()) as T
}

export const fetchShifts = () => request<ShiftListItem[]>('/api/shifts')

export const fetchSummary = (shiftId: string) =>
  request<ShiftSummary>(`/api/shifts/${encodeURIComponent(shiftId)}/summary`)

export const fetchTimeline = (shiftId: string) =>
  request<Timeline>(`/api/shifts/${encodeURIComponent(shiftId)}/timeline`)

export const fetchStops = (shiftId: string) =>
  request<StopListItem[]>(`/api/shifts/${encodeURIComponent(shiftId)}/stops`)

export const fetchSlowCycles = (shiftId: string) =>
  request<SlowCycles>(`/api/shifts/${encodeURIComponent(shiftId)}/slow-cycles`)

export const importShift = (path: string) =>
  request<ImportResult>('/api/import', {
    method: 'POST',
    body: JSON.stringify({ path }),
  })

export const importFiles = (files: File[]) => {
  const form = new FormData()
  files.forEach((file) => form.append('files', file))
  return request<ImportResult>('/api/import', { method: 'POST', body: form })
}

export const fetchStopCard = (recordId: string) =>
  request<StopCard>(`/api/stops/${encodeURIComponent(recordId)}`)

export const classifyStop = (recordId: string, force = true) =>
  request<StopCard>(
    `/api/stops/${encodeURIComponent(recordId)}/classify${force ? '?force=true' : ''}`,
    { method: 'POST' },
  )

export const saveDecision = (
  recordId: string,
  category: StopCategory,
  comment?: string,
) =>
  request<DecisionResponse>(`/api/stops/${encodeURIComponent(recordId)}/decision`, {
    method: 'POST',
    body: JSON.stringify({ category, comment: comment?.trim() || undefined, author: 'мастер' }),
  })

export function socketUrl(shiftId: string): string {
  const url = new URL(API_BASE, window.location.href)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.pathname = `/ws/shifts/${encodeURIComponent(shiftId)}`
  url.search = ''
  return url.toString()
}
