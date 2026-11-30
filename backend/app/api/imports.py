"""POST /api/import — загрузка CSV файлами (multipart) или по пути на сервере (JSON)."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from app.db import get_session
from app.importer import ImportResult, discover_sources, import_files, import_path
from app.schemas import ErrorResponse, ImportPathRequest, ImportResponse, ImportSourceOut
from app.stop_service import ClassificationStats, classify_shift_keys

router = APIRouter(tags=["импорт"])

# Swagger показывает оба варианта тела запроса
_OPENAPI_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": ImportPathRequest.model_json_schema()},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {"files": {"type": "array", "items": {"type": "string", "format": "binary"}}},
                    "required": ["files"],
                }
            },
        },
    }
}


def _to_response(result: ImportResult, stats: ClassificationStats | None) -> ImportResponse:
    return ImportResponse.model_validate(
        {
            "source": result.source,
            "shifts": result.shifts,
            "files": {k: asdict(v) for k, v in result.files.items()},
            "classification": asdict(stats) if stats else None,
            "warnings": [asdict(w) for w in result.warnings],
        }
    )


@router.get(
    "/import/sources",
    operation_id="listImportSources",
    summary="Наборы CSV, доступные для загрузки",
    description="Сканирует DATA_DIR. Экран импорта показывает этот список вместо жёстко заданных путей.",
    response_model=list[ImportSourceOut],
)
def list_sources() -> list[ImportSourceOut]:
    return [ImportSourceOut(**asdict(source)) for source in discover_sources()]


@router.post(
    "/import",
    operation_id="importData",
    summary="Загрузить набор CSV",
    description="Идемпотентно: повторная загрузка обновляет записи по ключам и не создаёт дублей. "
    "Атомарно: при ошибке валидации ничего не записывается.",
    response_model=ImportResponse,
    responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 415: {"model": ErrorResponse}},
    openapi_extra=_OPENAPI_BODY,
)
async def import_data(
    request: Request,
    classify: bool = Query(default=True, description="Сразу классифицировать остановки загруженных смен"),
    session: Session = Depends(get_session),
) -> ImportResponse:
    content_type = request.headers.get("content-type", "")

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        uploads = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
        if not uploads:
            raise HTTPException(400, "Не переданы файлы: используйте поле files (можно несколько)")
        files = {u.filename or "без_имени.csv": await u.read() for u in uploads}
        source = "upload: " + ", ".join(files)
        result = await run_in_threadpool(import_files, session, files, source)

    elif content_type.startswith("application/json"):
        try:
            body = ImportPathRequest.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            raise HTTPException(422, 'Ожидается JSON вида {"path": "data/basic/S01"}') from exc
        result = await run_in_threadpool(import_path, session, body.path)

    else:
        raise HTTPException(415, 'Поддерживаются multipart/form-data (поле files) и application/json ({"path": ...})')

    stats = await run_in_threadpool(classify_shift_keys, session, result.shift_keys) if classify else None
    return _to_response(result, stats)
