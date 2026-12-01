"""Зависимости FastAPI, собранные в алиасы.

`SessionDep` заменяет `session: Session = Depends(get_session)` в каждом эндпоинте: тип и способ
получения объявлены один раз, тесты подменяют зависимость через `app.dependency_overrides`.

`ApiKeyDep` — защита пишущих эндпоинтов. Читающие остаются публичными: экран смены read-mostly.
"""

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session

SessionDep = Annotated[Session, Depends(get_session)]

# shift_id уникален в системе, но если он встретится у двух станков — фильтр обязателен
MachineFilter = Annotated[str | None, Query(description="Нужен, только если shift_id есть у нескольких станков")]


def require_api_key(x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None) -> str | None:
    """Проверить `X-API-Key` на пишущих эндпоинтах. Возвращает метку автора или None.

    Пустой `API_KEY` — защита выключена: демо, тесты и жюри работают без ключа, а экран смены
    не требует настройки. На площадке `API_KEY` задаётся в `.env`, и в журнале рядом с именем
    из свободного поля `author` появляется метка ключа (`API_KEY_AUTHOR`).
    """
    expected = get_settings().api_key
    if not expected:
        return None
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(
            status_code=401,
            detail="Неверный ключ API: передайте заголовок X-API-Key",
            headers={"WWW-Authenticate": "X-API-Key"},
        )
    return get_settings().api_key_author


ApiKeyDep = Annotated[str | None, Depends(require_api_key)]

# Колонки author в master_decisions и NoteRequest — 128 символов
AUTHOR_MAX_LENGTH = 128
DEFAULT_AUTHOR = "мастер"


def resolve_author(author: str, key_label: str | None) -> str:
    """Автор записи с учётом ключа API.

    Без ключа (`key_label is None`) имя из тела сохраняется как есть. С ключом имя из формы остаётся,
    а рядом стоит метка ключа: она показывает, откуда пришла запись. Имя — свободный текст и
    принимается на доверии: метка не доказывает, что запись сделал именно этот человек.
    При обрезке до длины колонки режется имя, а не метка — метка должна остаться видимой.
    """
    if key_label is None:
        return author
    name = author.strip()
    if not name or name == DEFAULT_AUTHOR:
        return key_label[:AUTHOR_MAX_LENGTH]
    suffix = f" ({key_label})"
    if len(suffix) >= AUTHOR_MAX_LENGTH:
        # Метка сама длиннее колонки — сохраняем её целиком в пределах колонки, без имени
        return key_label[:AUTHOR_MAX_LENGTH]
    return f"{name[: AUTHOR_MAX_LENGTH - len(suffix)]}{suffix}"
