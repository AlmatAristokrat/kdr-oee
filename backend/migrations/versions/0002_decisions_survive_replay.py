"""решения мастера переживают прогон смены

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01 09:12:04.116780

Решение мастера — человеческий факт, а не производная журнала телеметрии. Прогон смены («Прогон
смены» / reset) очищает факты, но пересоздаёт те же `record_id`, поэтому решение остаётся в базе
и привязывается к остановке снова. Для этого у `master_decisions.stop_record_id` убирается внешний
ключ: пока он есть, либо `ON DELETE CASCADE` стирает решения вместе с интервалами, либо удаление
интервалов падает на нарушении FK.

`master_notes.created_at` — время записи заметки. Нужно, чтобы при равном перекрытии доказательством
становилась более поздняя заметка (мастер уточнил запись), а не первая из журнала.

`stop_classifications` намеренно остаётся с `ON DELETE CASCADE`: это кеш вердикта модели, он выведен
из фактов смены и должен умирать вместе с ними (ADR 0003).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import app.models

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DECISIONS = "master_decisions"
NOTES = "master_notes"
STOPS = "state_intervals"

# Имя, которое FK из 0001 получил на PostgreSQL автоматически (у констрейнта не было explicit name)
PG_FK = "master_decisions_stop_record_id_fkey"


def _drop_decisions_fk() -> None:
    """Снять FK `master_decisions.stop_record_id → state_intervals.record_id`."""
    op.drop_constraint(PG_FK, DECISIONS, type_="foreignkey")


def _create_decisions_fk() -> None:
    """Вернуть FK в том виде, в котором его создала 0001 — вместе с ON DELETE CASCADE."""
    op.create_foreign_key(PG_FK, DECISIONS, STOPS, ["stop_record_id"], ["record_id"], ondelete="CASCADE")


def upgrade() -> None:
    _drop_decisions_fk()

    # created_at: сначала nullable — у существующих строк значения нет
    with op.batch_alter_table(NOTES) as batch_op:
        batch_op.add_column(sa.Column("created_at", app.models.UTCDateTime(), nullable=True))
    # Бэкфилл из start: заметка описывает интервал, и раньше времени записи у неё не было
    op.execute(sa.text(f"UPDATE {NOTES} SET created_at = start WHERE created_at IS NULL"))
    with op.batch_alter_table(NOTES) as batch_op:
        batch_op.alter_column("created_at", existing_type=app.models.UTCDateTime(), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table(NOTES) as batch_op:
        batch_op.drop_column("created_at")

    # FK возвращается вместе с ON DELETE CASCADE. Если решения ссылаются на уже удалённые смены
    # (смену прогоняли после сброса), downgrade упадёт на нарушении FK — это честнее, чем тихо
    # удалить журнал человеческих решений или оставить его без констрейнта.
    _create_decisions_fk()
