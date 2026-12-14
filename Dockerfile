FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml README.md alembic.ini ./
COPY uv.lock* ./
COPY src ./src
COPY migrations ./migrations
COPY scripts ./scripts
RUN uv sync --no-dev
EXPOSE 8000
CMD ["uvicorn", "wallet.main:app", "--host", "0.0.0.0", "--port", "8000"]
