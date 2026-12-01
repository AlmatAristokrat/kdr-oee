import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import App from './App'
import * as fx from './test/fixtures'
import { stubApi } from './test/api'

// ru-RU отделяет разряды неразрывным пробелом — в ожиданиях это обычный пробел.
const text = (value: string | null | undefined): string => (value ?? '').replace(/\u00A0/g, ' ')

const kpiStrip = () => screen.getByRole('region', { name: 'Показатели смены' })

/** Показатель смены ищем по подписи: значение и пояснение лежат в той же карточке. */
const kpi = (label: string): string => {
  const card = within(kpiStrip()).getByText(label).parentElement
  if (!card) throw new Error(`У показателя «${label}» нет карточки`)
  return text(card.textContent)
}

const region = (name: string): HTMLElement => screen.getByRole('region', { name })

const openShift = async (): Promise<void> => {
  await screen.findByRole('region', { name: 'Показатели смены' })
}

beforeEach(() => {
  window.localStorage.clear()
  window.history.replaceState(null, '', '/')
})

describe('экран смены', () => {
  it('показывает шесть KPI эталонной смены S01', async () => {
    stubApi()
    render(<App />)
    await openShift()

    expect(kpi('План')).toContain('1 500 шт')
    expect(kpi('План')).toContain('макс. 1 800 · 91,2 % плана')
    expect(kpi('Годные')).toContain('1 368 шт')
    expect(kpi('Годные')).toContain('выпущено 1 440')
    expect(kpi('Недовыпуск')).toContain('132 шт')
    expect(kpi('Недовыпуск')).toContain('до плана годных')
    expect(kpi('Брак')).toContain('72 шт')
    expect(kpi('Брак')).toContain('5,0 % выпуска')
    expect(kpi('Простой')).toContain('50 мин')
    expect(kpi('Простой')).toContain('2 остановки')
    expect(kpi('OEE')).toContain('76,00 %')
    expect(kpi('OEE')).toContain('A × P × Q')

    // недовыпуск на эталонной смене — сигнал риска
    expect(within(kpiStrip()).getByText('Недовыпуск').parentElement).toHaveClass('is-risk')
  })

  it('показывает доступность, производительность и качество с двумя знаками', async () => {
    stubApi()
    render(<App />)
    await openShift()

    const summary = region('Составляющие OEE')
    // Значение с двумя знаками — единственное точное совпадение в блоке: в диалоге
    // расчёта те же слова стоят внутри длинных формул.
    const component = (value: string): string => {
      const item = within(summary).getByText(value).parentElement
      if (!item) throw new Error(`Нет составляющей со значением «${value}»`)
      return text(item.textContent)
    }

    expect(component('88,89 %')).toContain('Доступность')
    expect(component('88,89 %')).toContain('400 / 450 мин')
    expect(component('90,00 %')).toContain('Производительность')
    expect(component('95,00 %')).toContain('Качество')
    expect(component('95,00 %')).toContain('1 368 / 1 440 шт')
  })

  it('объясняет, куда ушли изделия, и сходится с максимумом 1800 шт', async () => {
    stubApi()
    render(<App />)
    await openShift()

    const losses = region('Куда ушли изделия')
    expect(losses).toHaveTextContent('Недовыпуск 132 шт.')
    expect(losses).toHaveTextContent('1 800 шт — теоретический максимум')
    expect(losses).toHaveTextContent(
      'Потери относительно максимума: простой — 200 шт (поломка 30 мин, ожидание сырья 20 мин), медленные циклы — 160 шт.',
    )

    const row = (label: string): string => {
      const line = within(losses).getByText(label).parentElement
      if (!line) throw new Error(`Нет строки «${label}»`)
      return text(line.textContent)
    }
    expect(row('Годные')).toContain('1 368шт')
    expect(row('Брак')).toContain('72шт')
    expect(row('Потери простоя')).toContain('200шт')
    expect(row('Медленные циклы')).toContain('160шт')
  })

  it('неполную смену помечает «оценка» и считает по наблюдаемому времени', async () => {
    stubApi({
      'GET /api/shifts/:shiftId/summary': () => ({ body: fx.incompleteSummary() }),
    })
    render(<App />)
    await openShift()

    expect(kpi('OEE')).toContain('A × P × Q · оценка')
    const notice = screen.getByText(/^Неполные данные/)
    expect(notice).toHaveTextContent('покрытие 77,8 %')
    expect(notice).toHaveTextContent('нет связи 100 мин')
    expect(notice).toHaveTextContent('по наблюдаемой части')
    expect(screen.getByText(/максимум за наблюдаемое время \(350 из 450 мин\)/)).toBeInTheDocument()
  })

  it('выполненный план называет «План выполнен» и не красит недовыпуск', async () => {
    stubApi({
      'GET /api/shifts/:shiftId/summary': () => ({ body: fx.fulfilledSummary() }),
      'GET /api/shifts/:shiftId/stops': () => ({
        body: fx.stops([{ decided_by_master: true }, { decided_by_master: true }]),
      }),
    })
    render(<App />)
    await openShift()

    expect(region('Куда ушли изделия')).toHaveTextContent('План выполнен.')
    expect(kpi('Недовыпуск')).toContain('0 шт')
    expect(within(kpiStrip()).getByText('Недовыпуск').parentElement).not.toHaveClass('is-risk')
  })

  it('журнал открывает карточку остановки, Esc закрывает её и возвращает фокус', async () => {
    const user = userEvent.setup()
    stubApi()
    render(<App />)
    await openShift()

    const journal = screen.getByText('Остановки').closest('section')
    if (!journal) throw new Error('Журнал остановок не найден')
    expect(within(journal).getByText('2 ждут проверки мастером')).toBeInTheDocument()

    const firstStop = within(journal).getByText('Поломка').closest('button')
    if (!firstStop) throw new Error('Первая остановка не найдена')
    await user.click(firstStop)

    expect(await screen.findByText('Карточка остановки')).toBeInTheDocument()
    // record_id исходных записей: сообщение станка и заметка мастера
    expect(screen.getAllByText('S01-A0').length).toBeGreaterThan(0)
    expect(screen.getAllByText(/^S01-N0/).length).toBeGreaterThan(0)

    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByText('Карточка остановки')).not.toBeInTheDocument())
    await waitFor(() => expect(firstStop).toHaveFocus())
  })

  it('при недоступном бэкенде объясняет причину и повторяет запрос', async () => {
    const user = userEvent.setup()
    const api = stubApi({
      'GET /api/shifts': () => {
        throw new TypeError('Failed to fetch')
      },
    })
    render(<App />)

    expect(await screen.findByText('Бэкенд не отвечает')).toBeInTheDocument()
    expect(screen.getByText('http://localhost:8000')).toBeInTheDocument()

    api.set('GET /api/shifts', () => ({ body: fx.shiftList() }))
    await user.click(screen.getByRole('button', { name: /Повторить/ }))

    await openShift()
    expect(kpi('OEE')).toContain('76,00 %')
  })
})

describe('ошибки связи', () => {
  it('при недоступном бэкенде говорит, куда обращался экран', async () => {
    stubApi({
      'GET /api/shifts': () => {
        throw new TypeError('Failed to fetch')
      },
    })
    render(<App />)

    expect(await screen.findByText(/Нет связи с сервером OEE \(http:\/\/localhost:8000\)/)).toBeInTheDocument()
  })
})
