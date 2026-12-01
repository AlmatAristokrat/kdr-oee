import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { StopDrawer } from './StopDrawer'
import { stubApi, type Api } from '../test/api'
import * as fx from '../test/fixtures'

type DrawerProps = {
  recordId?: string
  nextStopId?: string | null
  onNextStop?: () => void
  onClose?: () => void
  onDecided?: () => void
}

const renderDrawer = (props: DrawerProps = {}) => {
  const onNextStop = props.onNextStop ?? vi.fn()
  const onClose = props.onClose ?? vi.fn()
  const onDecided = props.onDecided ?? vi.fn()
  render(
    <StopDrawer
      recordId={props.recordId ?? 'S01-D0'}
      asOf={null}
      nextStopId={props.nextStopId ?? null}
      onNextStop={onNextStop}
      onClose={onClose}
      onDecided={onDecided}
    />,
  )
  return { onNextStop, onClose, onDecided }
}

/** Карточка загружена, когда появилось сообщение станка. */
const waitForCard = () => screen.findByText(/Зафиксировано падение давления в контуре/)

const decisionBody = (api: Api) =>
  api.last('POST /api/stops/:recordId/decision').body as Record<string, unknown>

beforeEach(() => {
  window.localStorage.clear()
})

describe('карточка остановки', () => {
  it('открывается, показывает длительность и обе исходные записи со ссылками', async () => {
    stubApi()
    renderDrawer()
    await waitForCard()

    expect(screen.getByText('S01-D0')).toBeInTheDocument()
    expect(screen.getByText('09:40–10:10')).toBeInTheDocument()
    expect(screen.getByText(/учтено/)).toHaveTextContent('учтено 30 мин в простое')
    expect(screen.getByText(/^TPA-01 · 1 нояб., 09:40/).parentElement).toHaveTextContent(
      'TPA-01 · 1 нояб., 09:40 · 30 мин',
    )

    // сообщение станка и заметка мастера — с номерами исходных записей
    expect(screen.getByText('Сообщение станка')).toBeInTheDocument()
    expect(screen.getAllByText('S01-A0').length).toBeGreaterThan(0)
    expect(screen.getByText('Заметка мастера')).toBeInTheDocument()
    expect(screen.getByText(/Устранили течь, после проверки запустились\./)).toBeInTheDocument()
    expect(screen.getByText(/^S01-N0 · 09:41–10:10/)).toBeInTheDocument()
  })

  it('подтверждение отправляет категорию ИИ и автора по умолчанию', async () => {
    const user = userEvent.setup()
    const api = stubApi()
    const { onDecided } = renderDrawer()
    await waitForCard()

    await user.click(screen.getByRole('button', { name: /^Подтвердить/ }))

    await waitFor(() => expect(onDecided).toHaveBeenCalled())
    expect(decisionBody(api)).toEqual({ category: 'поломка', author: 'мастер' })
    expect(await screen.findByText(/Решение сохранено/)).toBeInTheDocument()
  })

  it('исправление категории отправляет причину, комментарий и имя мастера', async () => {
    const user = userEvent.setup()
    const api = stubApi()
    renderDrawer()
    await waitForCard()

    await user.click(screen.getByRole('button', { name: /^Исправить$/ }))
    await user.click(screen.getByRole('button', { name: /^Ожидание сырья/ }))
    await user.type(
      screen.getByLabelText(/Комментарий/),
      'Течь из-за неплотно затянутого соединения после ТО',
    )
    await user.type(screen.getByLabelText('Мастер'), 'Иванов А.')
    await user.click(screen.getByRole('button', { name: /Сохранить причину/ }))

    await waitFor(() =>
      expect(api.find('POST /api/stops/:recordId/decision')).toHaveLength(1),
    )
    expect(decisionBody(api)).toEqual({
      category: 'ожидание сырья',
      comment: 'Течь из-за неплотно затянутого соединения после ТО',
      author: 'Иванов А.',
    })
    // автор решения виден и в текущем решении, и в истории
    expect((await screen.findAllByText('Иванов А. · 28 нояб., 18:10')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Ожидание сырья').length).toBeGreaterThan(0)
  })

  it('при «нужно уточнение» главная кнопка — «Уточнить причину»', async () => {
    const card = fx.stopCard()
    stubApi({
      'GET /api/stops/:recordId': () => ({
        body: {
          ...card,
          ai: {
            ...card.ai!,
            needs_clarification: true,
            clarification_question:
              'Остановка была из-за защиты гидронасоса или из-за отсутствия материала?',
            confidence: 0.55,
          },
        },
      }),
    })
    renderDrawer()
    await waitForCard()

    expect(screen.getByText('нужно уточнение')).toBeInTheDocument()
    expect(screen.getByText('ИИ просит уточнить')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Остановка была из-за защиты гидронасоса или из-за отсутствия материала?',
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Уточнить причину/ })).toHaveClass(
      'primary-button',
    )
    expect(screen.getByRole('button', { name: /^Оставить/ })).toHaveClass('secondary-button')
  })

  it('заметка с экрана подписана «с экрана · имя мастера»', async () => {
    const card = fx.stopCard()
    stubApi({
      'GET /api/stops/:recordId': () => ({
        body: {
          ...card,
          master_note: { ...card.master_note!, source: 'screen', author: 'Иванов А.' },
        },
      }),
    })
    renderDrawer()
    await waitForCard()

    expect(screen.getByText(/с экрана · Иванов А\./)).toBeInTheDocument()
  })

  it('добавляет заметку мастера и показывает её в карточке', async () => {
    const user = userEvent.setup()
    const api = stubApi()
    renderDrawer()
    await waitForCard()

    await user.click(screen.getByRole('button', { name: /Добавить заметку/ }))
    await user.type(
      screen.getByLabelText(/Что произошло на самом деле/),
      'Ждали гранулу, машина стояла без материала',
    )
    await user.click(screen.getByRole('button', { name: /Сохранить заметку/ }))

    await waitFor(() => expect(api.find('POST /api/stops/:recordId/note')).toHaveLength(1))
    expect(api.last('POST /api/stops/:recordId/note').body).toEqual({
      text: 'Ждали гранулу, машина стояла без материала',
      author: 'мастер',
    })
    expect(
      await screen.findByText(/Ждали гранулу, машина стояла без материала/),
    ).toBeInTheDocument()
    expect(screen.getByText(/с экрана · мастер/)).toBeInTheDocument()
  })

  it('401 при сохранении показывает понятную ошибку', async () => {
    const user = userEvent.setup()
    stubApi({
      'POST /api/stops/:recordId/decision': () => ({
        status: 401,
        body: { detail: 'Требуется ключ API: добавьте заголовок X-API-Key' },
      }),
    })
    renderDrawer()
    await waitForCard()

    await user.click(screen.getByRole('button', { name: /^Подтвердить/ }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Требуется ключ API: добавьте заголовок X-API-Key',
    )
    // решение не применилось: карточка осталась на кнопке подтверждения
    expect(screen.getByRole('button', { name: /^Подтвердить/ })).toBeInTheDocument()
  })

  it('после решения предлагает следующую непроверенную остановку', async () => {
    const user = userEvent.setup()
    stubApi()
    const onNextStop = vi.fn()
    renderDrawer({ nextStopId: 'S01-D2', onNextStop })
    await waitForCard()

    expect(
      screen.queryByRole('button', { name: /непроверенную остановку/ }),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /^Подтвердить/ }))
    const next = await screen.findByRole('button', { name: /непроверенную остановку/ })
    await user.click(next)

    expect(onNextStop).toHaveBeenCalledTimes(1)
  })
})
