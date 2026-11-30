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
OptionalMachineFilter = Annotated[str | None, Query()]


def require_api_key(x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None) -> str | None:
    """Проверить `X-API-Key` на пишущих эндпоинтах. Возвращает метку автора или None.

    Пустой `API_KEY` — защита выключена: демо, тесты и жюри работают без ключа, а экран смены
    не требует настройки. На площадке `API_KEY` задаётся в `.env`, и мастер видит в решениях
    метку ключа (`API_KEY_AUTHOR`) вместо свободного поля `author` из тела запроса.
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
