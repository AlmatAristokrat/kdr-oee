import { useEffect, useRef, useState, type FormEvent } from 'react'
import { fetchImportSources, importFiles, importShift, type ImportResult, type ImportSource } from '../api'
import { fmtInt } from '../format'
import { IconAlert, IconCheck, IconUpload, IconX } from './icons'

type Props = {
  onClose: () => void
  onImported: (shifts: string[]) => void
}

export function ImportDialog({ onClose, onImported }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const openerRef = useRef<HTMLElement | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [path, setPath] = useState('data/seed/S01')
  const [sources, setSources] = useState<ImportSource[]>([])
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)

  useEffect(() => {
    openerRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previous
    }
  }, [])

  useEffect(() => {
    // Список готовых наборов: экран не зашивает пути, которых может не быть на диске
    let alive = true
    fetchImportSources()
      .then((list) => {
        if (!alive) return
        setSources(list)
        if (list.length > 0) setPath((current) => (current === 'data/seed/S01' ? list[0].path : current))
      })
      .catch(() => {
        /* список — подсказка; ручной ввод пути остаётся рабочим */
      })
    return () => {
      alive = false
    }
  }, [])

  // Пока идёт загрузка, диалог не закрываем: иначе результат импорта теряется
  const close = () => {
    if (!busy) dialogRef.current?.close()
  }
  const handleClosed = () => {
    const opener = openerRef.current
    onClose()
    if (opener?.isConnected) window.requestAnimationFrame(() => opener.focus())
  }

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const source = path.trim()
    if (files.length === 0 && !source) return
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const response = files.length > 0 ? await importFiles(files) : await importShift(source)
      setResult(response)
      onImported(response.shifts)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось загрузить CSV')
    } finally {
      setBusy(false)
    }
  }

  const totals = result
    ? Object.values(result.files).reduce(
        (acc, file) => ({
          rows: acc.rows + file.rows,
          inserted: acc.inserted + file.inserted,
          updated: acc.updated + file.updated,
        }),
        { rows: 0, inserted: 0, updated: 0 },
      )
    : null

  return (
    <dialog
      ref={dialogRef}
      className="import-dialog"
      aria-labelledby="import-dialog-title"
      onClose={handleClosed}
      onCancel={(event) => {
        if (busy) event.preventDefault()
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) close()
      }}
    >
      <div className="import-sheet">
        <header className="sheet-head">
          <div>
            <span className="eyebrow">Данные</span>
            <h2 id="import-dialog-title">Загрузить смену из CSV</h2>
          </div>
          <button
            type="button"
            className="icon-button"
            onClick={close}
            disabled={busy}
            aria-label="Закрыть импорт"
          >
            <IconX size={18} />
          </button>
        </header>

        <p className="import-help">
          Укажите папку с CSV относительно корня проекта. Повторная загрузка обновляет записи по
          ключам и не создаёт дублей.
        </p>

        <form className="import-form" onSubmit={submit}>
          <label className="comment-field">
            <span className="field-label">Папка с CSV на сервере</span>
            <input
              className="import-input"
              value={path}
              onChange={(event) => setPath(event.target.value)}
              placeholder="data/seed/S01"
              disabled={busy || files.length > 0}
              autoFocus
            />
          </label>

          {sources.length > 0 && (
            <div className="import-presets">
              {sources.map((source) => (
                <button
                  key={source.path}
                  type="button"
                  className={`ghost-button${source.path === path ? ' is-active' : ''}`}
                  onClick={() => setPath(source.path)}
                  disabled={busy || files.length > 0}
                  title={source.path}
                >
                  {source.shift_ids.join(', ') || source.path}
                  <span className="soft-badge">{source.machine_ids.join(', ')}</span>
                </button>
              ))}
            </div>
          )}

          <div className="import-or">или загрузите CSV-файлы с компьютера</div>

          <button
            type="button"
            className="ghost-button import-file"
            onClick={() => fileInputRef.current?.click()}
            disabled={busy}
            aria-label={files.length > 0 ? 'Выбрать другие CSV-файлы' : 'Выбрать CSV-файлы'}
          >
            <IconUpload size={15} />
            {files.length > 0 ? 'Выбрать другие файлы' : 'Выбрать CSV-файлы'}
          </button>
          <input
            ref={fileInputRef}
            className="import-file-input"
            type="file"
            multiple
            accept=".csv,text/csv"
            disabled={busy}
            tabIndex={-1}
            onChange={(event) => {
              setFiles(Array.from(event.target.files ?? []))
              setResult(null)
              setError(null)
            }}
          />

          {files.length > 0 && (
            <div className="import-files">
              <span>
                Выбрано файлов: <strong>{files.length}</strong>
              </span>
              <button
                type="button"
                className="notice-action"
                disabled={busy}
                onClick={() => {
                  setFiles([])
                  if (fileInputRef.current) fileInputRef.current.value = ''
                }}
              >
                Очистить
              </button>
              <p>{files.map((file) => file.name).join(', ')}</p>
            </div>
          )}

          <button
            type="submit"
            className="primary-button"
            disabled={busy || (files.length === 0 && !path.trim())}
          >
            <IconUpload size={16} />
            {busy
              ? 'Загружаем и размечаем…'
              : files.length > 0
                ? 'Загрузить файлы'
                : 'Загрузить'}
          </button>
        </form>

        {error && (
          <div className="action-error" role="alert">
            <IconAlert size={16} />
            {error}
          </div>
        )}

        {result && totals && (
          <section className="import-result">
            <div className="import-result-head">
              <IconCheck size={17} />
              <strong>Импорт завершён</strong>
              <span className="panel-badge">{result.shifts.join(', ') || 'нет смен'}</span>
            </div>

            <div className="import-stats">
              <div>
                <span>Строк</span>
                <strong>{fmtInt(totals.rows)}</strong>
              </div>
              <div>
                <span>Добавлено</span>
                <strong>{fmtInt(totals.inserted)}</strong>
              </div>
              <div>
                <span>Обновлено</span>
                <strong>{fmtInt(totals.updated)}</strong>
              </div>
              <div title="Сколько остановок классифицировано заново, а сколько взято из кеша">
                <span>ИИ: новых / кеш</span>
                <strong>
                  {fmtInt(result.classification?.classified ?? 0)} /{' '}
                  {fmtInt(result.classification?.cached ?? 0)}
                </strong>
              </div>
            </div>

            {result.warnings.length > 0 && (
              <div className="import-warnings">
                <span className="field-label">Предупреждения · {result.warnings.length}</span>
                {result.warnings.slice(0, 5).map((warning, index) => (
                  <p key={`${warning.code}-${warning.file}-${warning.row}-${index}`}>
                    {warning.file ? `${warning.file}: ` : ''}
                    {warning.message}
                  </p>
                ))}
              </div>
            )}

            <button type="button" className="primary-button" onClick={close}>
              Готово
            </button>
          </section>
        )}
      </div>
    </dialog>
  )
}
