import { useState } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ImportDialog } from './ImportDialog'
import { stubApi } from '../test/api'

const fileInput = (): HTMLInputElement => {
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')
  if (!input) throw new Error('В диалоге импорта нет поля выбора файлов')
  return input
}

/** Обёртка с кнопкой-открывашкой: проверяем возврат фокуса после Esc. */
function ImportHarness({ onImported }: { onImported: (shifts: string[]) => void }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Открыть импорт
      </button>
      {open && <ImportDialog onClose={() => setOpen(false)} onImported={onImported} />}
    </>
  )
}

describe('диалог импорта', () => {
  it('показывает наборы с сервера и загружает выбранные файлы', async () => {
    const user = userEvent.setup()
    const api = stubApi()
    const onImported = vi.fn()
    render(<ImportDialog onClose={vi.fn()} onImported={onImported} />)

    // наборы CSV приходят из API, экран не хардкодит пути
    expect(await screen.findByRole('button', { name: /S01/ })).toBeInTheDocument()

    await user.upload(
      fileInput(),
      new File(['state,start\nSTOP,2026-11-01T09:40:00+05:00'], 'states.csv', {
        type: 'text/csv',
      }),
    )

    expect(screen.getByText(/Выбрано файлов/)).toHaveTextContent('Выбрано файлов: 1')
    expect(screen.getByText('states.csv')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Загрузить файлы/ }))

    expect(await screen.findByText('Импорт завершён')).toBeInTheDocument()
    expect(api.find('POST /api/import')).toHaveLength(1)
    expect(onImported).toHaveBeenCalledWith(['S01'])
    expect(screen.getByText('Строк').parentElement).toHaveTextContent('728')
  })

  it('показывает ошибку импорта от сервера', async () => {
    const user = userEvent.setup()
    stubApi({
      'POST /api/import': () => ({
        status: 400,
        body: { detail: 'В cycles.csv нет колонки cycle_no' },
      }),
    })
    render(<ImportDialog onClose={vi.fn()} onImported={vi.fn()} />)

    await user.upload(
      fileInput(),
      new File(['shift_id\nS01'], 'cycles.csv', { type: 'text/csv' }),
    )
    await user.click(screen.getByRole('button', { name: /Загрузить файлы/ }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'В cycles.csv нет колонки cycle_no',
    )
    expect(screen.queryByText('Импорт завершён')).not.toBeInTheDocument()
  })

  it('Esc закрывает диалог и возвращает фокус на кнопку', async () => {
    const user = userEvent.setup()
    stubApi()
    render(<ImportHarness onImported={vi.fn()} />)

    const opener = screen.getByRole('button', { name: 'Открыть импорт' })
    await user.click(opener)
    expect(screen.getByText('Загрузить смену из CSV')).toBeInTheDocument()

    await user.keyboard('{Escape}')

    await waitFor(() =>
      expect(screen.queryByText('Загрузить смену из CSV')).not.toBeInTheDocument(),
    )
    await waitFor(() => expect(opener).toHaveFocus())
  })
})
