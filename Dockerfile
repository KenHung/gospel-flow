FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PORT=8080

WORKDIR /app

# Install runtime dependencies from lockfile
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy backend code, docs, and roleplay skill references (preserving symlinks to docs/)
COPY backend ./backend
COPY roleplay_server.py ./
COPY docs ./docs
COPY .agents/skills/needgod-roleplay-sim ./.agents/skills/needgod-roleplay-sim

# Run as non-root user
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080

CMD ["sh", "-c", "exec /app/.venv/bin/uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8080} --log-level warning"]
