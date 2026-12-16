FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.10.4 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

COPY pyproject.toml uv.lock README.md LICENSE alembic.ini ./
COPY backend ./backend

# Optional mirror override for restricted networks (unset uses Playwright defaults).
ARG PLAYWRIGHT_DOWNLOAD_HOST

# Runtime browser observe uses Playwright Chromium inside this image only; the
# browser bundle lives in a shared, world-readable path for the non-root runtime user.
RUN uv sync --frozen --no-dev --no-editable \
    && apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && /opt/venv/bin/playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R a+rX /ms-playwright \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /opt/venv

USER appuser

EXPOSE 8000

CMD ["/opt/venv/bin/uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
