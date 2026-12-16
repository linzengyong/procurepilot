# Pure fixture HTTP server: never launches Chromium, so no Playwright browser install here.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.10.4 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

COPY pyproject.toml uv.lock README.md LICENSE ./
COPY backend ./backend
COPY fixture ./fixture

RUN uv sync --frozen --no-dev --no-editable \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /opt/venv

USER appuser

EXPOSE 8100

CMD ["/opt/venv/bin/uvicorn", "fixture.main:app", "--host", "0.0.0.0", "--port", "8100"]
