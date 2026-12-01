"""заметка мастера помнит, откуда пришла и кто её написал

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-02 10:00:00.000000

Заметка с экрана — человеческий ввод, а не производная журнала телеметрии: прогон смены удаляет
импортированные заметки и заметки из событий, но оставляет написанные мастером на экране.

`source` различает три пути появления заметки:
- `import` — строка из notes.csv;
- `event` — событие шлюза/эмулятора;
- `screen` — мастер написал на экране остановки.

`author` хранит имя мастера у заметки с экрана. У импортированных и событийных заметок автора
нет — NULL: CSV и контроллер его не передают.

Бэкфилл существующих строк: экранные заметки имели `record_id` вида `S01-D0-MN0` (суффикс `-MN`),
поэтому они получают `screen`, остальные — `import`. Автор у старых строк остаётся NULL: колонки
ещё не было.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOTES = "master_notes"


def upgrade() -> None:
    # Сначала nullable: у существующих строк значения ещё нет
    with op.batch_alter_table(NOTES) as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("author", sa.String(length=128), nullable=True))
    notes = sa.table(NOTES, sa.column("record_id", sa.String), sa.column("source", sa.String))
    op.execute(notes.update().where(notes.c.record_id.like("%-MN%")).values(source="screen"))
    op.execute(notes.update().where(~notes.c.record_id.like("%-MN%")).values(source="import"))
    with op.batch_alter_table(NOTES) as batch_op:
        batch_op.alter_column("source", existing_type=sa.String(length=16), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table(NOTES) as batch_op:
        batch_op.drop_column("author")
        batch_op.drop_column("source")
