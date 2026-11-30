"""POST /api/import — загрузка CSV файлами (multipart) или по пути на сервере (JSON)."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from app.config import get_settings, resolve_project_path
from app.dependencies import SessionDep, require_api_key
from app.importer import ImportResult, ImportSourceError, discover_sources, import_files, import_path, read_source
from app.schemas import ErrorResponse, ImportPathRequest, ImportResponse, ImportSourceOut
from app.stop_service import ClassificationStats, classify_shift_keys

router = APIRouter(tags=["импорт"])

# Больше файлов в одном запросе не бывает: набор смены — это shifts, states, cycles, messages, notes, quality
_MAX_UPLOAD_FILES = 10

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


def _too_large(limit: int) -> HTTPException:
    return HTTPException(413, f"Слишком большой импорт: лимит {limit // (1024 * 1024)} МБ на запрос")


def _check_declared_size(request: Request) -> None:
    """Отсечь заведомо большой запрос по Content-Length — до чтения тела и разбора multipart."""
    declared = request.headers.get("content-length", "")
    limit = get_settings().max_upload_bytes
    if declared.isdigit() and int(declared) > limit:
        raise _too_large(limit)


def _check_uploads(uploads: list[UploadFile]) -> None:
    """Лимит на число файлов и на их суммарный размер (до `read()` в память)."""
    if len(uploads) > _MAX_UPLOAD_FILES:
        raise HTTPException(413, f"Слишком много файлов: {len(uploads)}, максимум {_MAX_UPLOAD_FILES}")
    limit = get_settings().max_upload_bytes
    total = sum(upload.size or 0 for upload in uploads)
    if total > limit or any((upload.size or 0) > limit for upload in uploads):
        raise _too_large(limit)


def _count_source_rows(raw_path: str) -> int:
    """Строк данных в наборе CSV (без заголовков) — считаем до записи в БД."""
    files = read_source(resolve_project_path(raw_path))
    return sum(max(len(content.splitlines()) - 1, 0) for content in files.values())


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
    "Атомарно: при ошибке валидации ничего не записывается. "
    "Лимиты: MAX_UPLOAD_BYTES на запрос, MAX_IMPORT_ROWS строк в одном импорте.",
    response_model=ImportResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
    },
    openapi_extra=_OPENAPI_BODY,
    # Пишущий эндпоинт: при заданном API_KEY нужен заголовок X-API-Key
    dependencies=[Depends(require_api_key)],
)
async def import_data(
    request: Request,
    session: SessionDep,
    classify: bool = Query(default=True, description="Сразу классифицировать остановки загруженных смен"),
) -> ImportResponse:
    content_type = request.headers.get("content-type", "")

    if content_type.startswith("multipart/form-data"):
        _check_declared_size(request)
        form = await request.form()
        uploads = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
        if not uploads:
            raise HTTPException(400, "Не переданы файлы: используйте поле files (можно несколько)")
        _check_uploads(uploads)
        files = {u.filename or "без_имени.csv": await u.read() for u in uploads}
        source = "upload: " + ", ".join(files)
        result = await run_in_threadpool(import_files, session, files, source)

    elif content_type.startswith("application/json"):
        try:
            body = ImportPathRequest.model_validate(await request.json())
        except (ValidationError, ValueError) as exc:
            raise HTTPException(422, 'Ожидается JSON вида {"path": "data/basic/S01"}') from exc
        # Строки считаем до импорта: import_files коммитит сам, откатывать после него нечего.
        # Путь вне DATA_DIR не считаем — его отклонит импортёр с понятной ошибкой.
        limit_rows = get_settings().max_import_rows
        if resolve_project_path(body.path).is_relative_to(get_settings().resolved_data_dir):
            try:
                rows = _count_source_rows(body.path)
            except ImportSourceError:
                rows = 0  # ошибку источника (нет пути, нет CSV) покажет сам импортёр
            if rows > limit_rows:
                raise HTTPException(413, f"Импорт больше {limit_rows} строк: разбейте выгрузку по сменам")
        result = await run_in_threadpool(import_path, session, body.path)

    else:
        raise HTTPException(415, 'Поддерживаются multipart/form-data (поле files) и application/json ({"path": ...})')

    stats = await run_in_threadpool(classify_shift_keys, session, result.shift_keys) if classify else None
    return _to_response(result, stats)
