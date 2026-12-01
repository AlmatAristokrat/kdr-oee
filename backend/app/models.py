"""ORM-модели (SQLAlchemy 2.0).

Естественные ключи берутся из исходных данных:
- смена — (machine_id, shift_id);
- записи журналов (states, messages, notes) — record_id, уникальный номер исходной записи;
- цикл — (machine_id, shift_id, cycle_no).
Поэтому повторный импорт — это upsert по ключу, без дублей.

Время хранится в UTC (UTCDateTime), наружу отдаётся в часовом поясе завода.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class UTCDateTime(TypeDecorator[datetime]):
    """Хранит timezone-aware время в UTC. SQLite не умеет таймзоны — пишем naive UTC и восстанавливаем при чтении."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError(f"Время без часового пояса недопустимо: {value!r}")
        utc_value = value.astimezone(UTC)
        return utc_value.replace(tzinfo=None) if dialect.name == "sqlite" else utc_value

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def _shift_fk() -> ForeignKeyConstraint:
    """Составной внешний ключ на смену — у каждой таблицы фактов."""
    return ForeignKeyConstraint(
        ["machine_id", "shift_id"],
        ["shifts.machine_id", "shifts.shift_id"],
        ondelete="CASCADE",
    )


# --- Справочники и план -------------------------------------------------------------------------


class Machine(Base):
    __tablename__ = "machines"

    machine_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    shifts: Mapped[list["Shift"]] = relationship(back_populates="machine")


class Shift(Base):
    """Сменное задание (вносит плановик или мастер)."""

    __tablename__ = "shifts"

    machine_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("machines.machine_id", ondelete="CASCADE"), primary_key=True
    )
    shift_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    product: Mapped[str] = mapped_column(String(255))
    start: Mapped[datetime] = mapped_column(UTCDateTime)
    end: Mapped[datetime] = mapped_column(UTCDateTime)
    planned_seconds: Mapped[int] = mapped_column(Integer)  # перерыв уже вычтен
    ideal_cycle_s: Mapped[float] = mapped_column(Float)
    active_cavities: Mapped[int] = mapped_column(Integer)
    target_good: Mapped[int] = mapped_column(Integer)

    machine: Mapped[Machine] = relationship(back_populates="shifts")

    __table_args__ = (Index("ix_shifts_shift_id", "shift_id"), Index("ix_shifts_start", "start"))


class PlannedBreak(Base):
    __tablename__ = "planned_breaks"

    machine_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shift_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    start: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    end: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (_shift_fk(),)


# --- Факты смены --------------------------------------------------------------------------------


class StateInterval(Base):
    """Журнал состояний от системы сбора сигналов. end = NULL — состояние ещё длится (живой режим)."""

    __tablename__ = "state_intervals"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    machine_id: Mapped[str] = mapped_column(String(64))
    shift_id: Mapped[str] = mapped_column(String(64))
    start: Mapped[datetime] = mapped_column(UTCDateTime)
    end: Mapped[datetime | None] = mapped_column(UTCDateTime)
    state: Mapped[str] = mapped_column(String(16))  # RUN | STOP | BREAK | NO_SIGNAL

    __table_args__ = (
        _shift_fk(),
        Index("ix_state_intervals_shift", "machine_id", "shift_id", "start"),
    )


class MachineMessage(Base):
    """Сообщение контроллера станка."""

    __tablename__ = "machine_messages"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    machine_id: Mapped[str] = mapped_column(String(64))
    shift_id: Mapped[str] = mapped_column(String(64))
    time: Mapped[datetime] = mapped_column(UTCDateTime)
    text: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        _shift_fk(),
        Index("ix_machine_messages_shift", "machine_id", "shift_id", "time"),
    )


class MasterNote(Base):
    """Заметка мастера: объясняет уже зарегистрированное событие."""

    __tablename__ = "master_notes"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    machine_id: Mapped[str] = mapped_column(String(64))
    shift_id: Mapped[str] = mapped_column(String(64))
    start: Mapped[datetime] = mapped_column(UTCDateTime)
    end: Mapped[datetime] = mapped_column(UTCDateTime)
    text: Mapped[str] = mapped_column(Text)
    # Когда заметку записали: при равном перекрытии доказательством становится более поздняя заметка
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # Откуда заметка: import (CSV), event (шлюз/эмулятор) или screen (мастер написал на экране).
    # Заметка с экрана — человеческий ввод, поэтому прогон смены её не удаляет (ADR 0009).
    source: Mapped[str] = mapped_column(String(16), default="import")  # import | event | screen
    # Имя мастера — только у заметки с экрана; импорт и события автора не знают.
    author: Mapped[str | None] = mapped_column(String(128))

    __table_args__ = (
        _shift_fk(),
        Index("ix_master_notes_shift", "machine_id", "shift_id", "start"),
    )


class QualityReport(Base):
    """Сводка ОТК по смене. scope: whole_shift | observed_cycles_only."""

    __tablename__ = "quality_reports"

    machine_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shift_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32))
    produced: Mapped[int] = mapped_column(Integer)
    rejected: Mapped[int] = mapped_column(Integer)

    __table_args__ = (_shift_fk(),)


class Cycle(Base):
    """Сигнал контроллера о завершении цикла."""

    __tablename__ = "cycles"

    machine_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    shift_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    cycle_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    end: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_s: Mapped[float] = mapped_column(Float)
    produced: Mapped[int] = mapped_column(Integer)

    __table_args__ = (_shift_fk(),)


# --- Разбор остановок ---------------------------------------------------------------------------


class StopClassification(Base):
    """Результат ИИ по остановке. Append-only: актуальный — тот, чей input_hash совпадает с входными."""

    __tablename__ = "stop_classifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stop_record_id: Mapped[str] = mapped_column(String(64), ForeignKey("state_intervals.record_id", ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    explanation: Mapped[str] = mapped_column(Text)
    evidence_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    needs_clarification: Mapped[bool] = mapped_column(Boolean, default=False)
    clarification_question: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))  # llm | rules
    model: Mapped[str | None] = mapped_column(String(128))
    # Хеш исходных данных (границы STOP, сообщение, заметка): по нему понимаем, что кеш устарел
    input_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    __table_args__ = (Index("ix_stop_classifications_stop", "stop_record_id", "created_at"),)


class MasterDecision(Base):
    """Решение мастера по категории. История хранится целиком, актуальное — последнее.

    `stop_record_id` намеренно без внешнего ключа: решение — человеческий факт, а не производная
    журнала телеметрии. Сброс смены и прогон эмулятора удаляют интервалы и пересоздают их с теми же
    `record_id`, и решение привязывается к остановке снова, вместо того чтобы исчезнуть.
    """

    __tablename__ = "master_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stop_record_id: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(32))
    comment: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(128), default="мастер")
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    __table_args__ = (Index("ix_master_decisions_stop", "stop_record_id", "decided_at"),)


class ImportRun(Base):
    """Журнал загрузок: откуда, когда, сколько строк и какие предупреждения — для аудита на пилоте."""

    __tablename__ = "import_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(1024))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
