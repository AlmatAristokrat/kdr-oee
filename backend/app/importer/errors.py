"""Ошибки и предупреждения импорта — общий язык для всех модулей пакета."""

from dataclasses import dataclass


@dataclass
class ImportIssue:
    """Ошибка или предупреждение импорта — в виде, пригодном для показа пользователю."""

    code: str
    message: str
    file: str | None = None
    row: int | None = None  # номер строки в файле, заголовок — строка 1
    machine_id: str | None = None
    shift_id: str | None = None


class ImportValidationError(Exception):
    """Данные не прошли проверку; транзакция откатана."""

    def __init__(self, errors: list[ImportIssue]) -> None:
        self.errors = errors
        super().__init__(f"Импорт отклонён: найдено ошибок — {len(errors)}, данные не записаны")


class ImportSourceError(Exception):
    """Источник не найден или недоступен (путь, набор файлов)."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        self.status_code = status_code
        super().__init__(message)
