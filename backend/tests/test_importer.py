"""Импорт: загрузка S01, идемпотентность, валидация и атомарность."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.importer import ImportValidationError, import_files, import_path
from tests.conftest import S01_DIR, read_s01

EXPECTED_ROWS = {"shifts": 1, "planned_breaks": 1, "states": 7, "messages": 2, "notes": 2, "quality": 1, "cycles": 720}
PLUS5 = timezone(timedelta(hours=5))


def _count(session: Session, model: type[models.Base]) -> int:
    return session.scalar(select(func.count()).select_from(model))


def _replace(files: dict[str, bytes], name: str, old: str, new: str) -> dict[str, bytes]:
    text = files[name].decode("utf-8-sig")
    assert old in text, f"в {name} нет «{old}»"
    return {**files, name: text.replace(old, new).encode("utf-8-sig")}


def test_import_s01_loads_all_rows_without_warnings(session: Session) -> None:
    result = import_path(session, str(S01_DIR))

    assert result.shifts == ["S01"]
    assert {k: v.rows for k, v in result.files.items()} == EXPECTED_ROWS
    assert all(v.inserted == v.rows and v.updated == 0 for v in result.files.values())
    assert result.warnings == []
    assert _count(session, models.Cycle) == 720


def test_import_is_idempotent(session: Session) -> None:
    import_path(session, str(S01_DIR))
    second = import_path(session, str(S01_DIR))

    assert all(v.inserted == 0 and v.updated == v.rows for v in second.files.values())
    assert _count(session, models.StateInterval) == 7
    assert _count(session, models.Cycle) == 720
    assert _count(session, models.Shift) == 1


def test_times_are_timezone_aware(session: Session) -> None:
    import_path(session, str(S01_DIR))
    shift = session.get(models.Shift, ("TPA-01", "S01"))
    stop = session.get(models.StateInterval, "S01-D0")

    assert shift.start.tzinfo is not None
    assert shift.start == datetime(2026, 11, 1, 8, 0, tzinfo=PLUS5)
    assert (stop.end - stop.start) == timedelta(minutes=30)


def test_missing_column_rejects_whole_import(session: Session) -> None:
    files = _replace(read_s01(), "states.csv", "end,state\r\n", "end,status\r\n")
    with pytest.raises(ImportValidationError) as exc:
        import_files(session, files, "test")

    assert [e.code for e in exc.value.errors] == ["missing_columns"]
    assert "state" in exc.value.errors[0].message
    assert _count(session, models.Shift) == 0  # ничего не записано


def test_end_before_start_reports_row_number(session: Session) -> None:
    files = _replace(read_s01(), "notes.csv",
                     "2026-11-01T09:41:00+05:00,2026-11-01T10:10:00+05:00",
                     "2026-11-01T10:10:00+05:00,2026-11-01T09:41:00+05:00")
    with pytest.raises(ImportValidationError) as exc:
        import_files(session, files, "test")

    error = exc.value.errors[0]
    assert (error.code, error.file, error.row) == ("end_not_after_start", "notes.csv", 2)


def test_naive_datetime_is_rejected(session: Session) -> None:
    files = _replace(read_s01(), "messages.csv", "2026-11-01T09:40:07+05:00", "2026-11-01T09:40:07")
    with pytest.raises(ImportValidationError) as exc:
        import_files(session, files, "test")
    assert exc.value.errors[0].code == "naive_datetime"


def test_overlapping_states_roll_back(session: Session) -> None:
    # Остановка D0 «наезжает» на следующий RUN
    files = _replace(read_s01(), "states.csv",
                     "S01-D0,2026-11-01T09:40:00+05:00,2026-11-01T10:10:00+05:00",
                     "S01-D0,2026-11-01T09:40:00+05:00,2026-11-01T10:30:00+05:00")
    with pytest.raises(ImportValidationError) as exc:
        import_files(session, files, "test")

    assert any(e.code == "states_overlap" for e in exc.value.errors)
    assert _count(session, models.Shift) == 0
    assert _count(session, models.StateInterval) == 0


def test_cycles_mismatch_is_warning_not_error(session: Session) -> None:
    files = _replace(read_s01(), "quality.csv", "whole_shift,1440,72", "whole_shift,1442,72")
    result = import_files(session, files, "test")

    assert [w.code for w in result.warnings] == ["cycles_mismatch"]
    assert "1440" in result.warnings[0].message and "1442" in result.warnings[0].message


def test_partial_import_requires_existing_shift(session: Session) -> None:
    notes_only = {"notes.csv": read_s01()["notes.csv"]}
    with pytest.raises(ImportValidationError) as exc:
        import_files(session, notes_only, "test")
    assert exc.value.errors[0].code == "shift_not_found"

    import_path(session, str(S01_DIR))
    updated = _replace(notes_only, "notes.csv", "Устранили течь", "Устранили течь в контуре")
    result = import_files(session, updated, "test")
    assert result.files["notes"].updated == 2
    assert "в контуре" in session.get(models.MasterNote, "S01-N0").text


def test_duplicate_record_id_in_file(session: Session) -> None:
    files = _replace(read_s01(), "states.csv", "S01-R3,", "S01-R2,")
    with pytest.raises(ImportValidationError) as exc:
        import_files(session, files, "test")
    assert exc.value.errors[0].code == "duplicate_key"


# --- API ----------------------------------------------------------------------------------------


def test_api_import_by_path_then_idempotent(client: TestClient) -> None:
    body = {"path": str(S01_DIR)}
    first = client.post("/api/import", json=body)
    assert first.status_code == 200, first.text
    assert first.json()["files"]["cycles"] == {"rows": 720, "inserted": 720, "updated": 0}

    second = client.post("/api/import", json=body).json()
    assert second["files"]["states"] == {"rows": 7, "inserted": 0, "updated": 7}


def test_api_import_multipart(client: TestClient) -> None:
    files = [("files", (name, content, "text/csv")) for name, content in read_s01().items()]
    resp = client.post("/api/import", files=files)
    assert resp.status_code == 200, resp.text
    assert resp.json()["shifts"] == ["S01"]
    assert resp.json()["warnings"] == []


def test_api_import_errors(client: TestClient) -> None:
    outside = client.post("/api/import", json={"path": "/etc"})
    assert outside.status_code == 400
    assert "внутри каталога данных" in outside.json()["detail"]

    missing = client.post("/api/import", json={"path": str(S01_DIR.parent / "S99")})
    assert missing.status_code == 404

    bad = {"states.csv": b"machine_id,shift_id\nTPA-01,S01\n"}
    resp = client.post("/api/import", files=[("files", (n, c, "text/csv")) for n, c in bad.items()])
    assert resp.status_code == 400
    assert resp.json()["errors"][0]["code"] == "missing_columns"
