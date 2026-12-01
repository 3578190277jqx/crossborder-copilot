FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY backend/pyproject.toml /app/backend/pyproject.toml
WORKDIR /app/backend
RUN uv sync --no-dev

COPY backend /app/backend
COPY skills /app/skills

EXPOSE 8000

CMD ["sh", "-c", "uv run python -m app.core.migrate && exec uv run uvicorn app.main:app --host 0.0.0.0 --port 8000"]
