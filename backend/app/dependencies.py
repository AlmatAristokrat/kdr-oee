"""Зависимости FastAPI, собранные в алиасы.

`SessionDep` заменяет `session: Session = Depends(get_session)` в каждом эндпоинте: тип и способ
получения объявлены один раз, тесты подменяют зависимость через `app.dependency_overrides`.
"""

from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session

SessionDep = Annotated[Session, Depends(get_session)]

# shift_id уникален в системе, но если он встретится у двух станков — фильтр обязателен
MachineFilter = Annotated[str | None, Query(description="Нужен, только если shift_id есть у нескольких станков")]
OptionalMachineFilter = Annotated[str | None, Query()]
