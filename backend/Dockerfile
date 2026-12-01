FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# uv — тот же инструмент, что и локально: версии зависимостей берутся из uv.lock,
# а не из requirements.txt, поэтому образ и рабочая машина не расходятся.
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

# Процесс не работает от root.
RUN useradd --create-home --uid 10001 app && chown -R app:app /app

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY --chown=app:app backend ./backend
COPY --chown=app:app data/seed ./data/seed

RUN uv sync --frozen --no-dev

USER app

# DATABASE_URL приходит из compose/.env: по умолчанию — PostgreSQL на localhost.
# Схема применяется на старте приложения (AUTO_MIGRATE=true) — отдельный entrypoint не нужен.
WORKDIR /app/backend
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
