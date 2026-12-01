import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// jsdom не реализует модальные <dialog>: ни showModal/close, ни закрытие по Esc.
// Полифилл повторяет только то поведение браузера, на которое опирается интерфейс:
// атрибут open, событие cancel (его можно отменить) и событие close.
type DialogPrototype = HTMLDialogElement & {
  showModal?: () => void
  show?: () => void
  close?: (returnValue?: string) => void
}

const dialogPrototype = window.HTMLDialogElement?.prototype as DialogPrototype | undefined

if (dialogPrototype && typeof dialogPrototype.showModal !== 'function') {
  dialogPrototype.showModal = function showModal(this: HTMLDialogElement) {
    this.setAttribute('open', '')
  }
  dialogPrototype.show = function show(this: HTMLDialogElement) {
    this.setAttribute('open', '')
  }
  dialogPrototype.close = function close(this: HTMLDialogElement, returnValue?: string) {
    if (!this.hasAttribute('open')) return
    if (returnValue !== undefined) this.returnValue = returnValue
    this.removeAttribute('open')
    this.dispatchEvent(new Event('close'))
  }
}

// Esc закрывает верхний открытый диалог — как в браузере: сначала cancel, потом close.
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return
  const open = Array.from(document.querySelectorAll('dialog[open]'))
  const dialog = open[open.length - 1] as DialogPrototype | undefined
  if (!dialog?.close) return
  const cancel = new Event('cancel', { cancelable: true })
  if (dialog.dispatchEvent(cancel)) {
    event.preventDefault()
    dialog.close()
  }
})

// jsdom не умеет прокрутку, а экран смены прокручивает журнал остановок.
Element.prototype.scrollIntoView = () => {}

// Настоящий WebSocket в тестах не нужен и опасен: он пошёл бы на живой localhost:8000.
// Тесты, которым нужен канал, подменяют его своим фейком через vi.stubGlobal.
class SilentWebSocket {
  onopen: ((event: Event) => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null
  readonly url: string

  constructor(url: string | URL) {
    this.url = String(url)
  }

  close() {}
}

globalThis.WebSocket = SilentWebSocket as unknown as typeof WebSocket

afterEach(() => {
  cleanup()
})
