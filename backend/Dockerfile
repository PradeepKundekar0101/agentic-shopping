FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY config.yaml ./
# Data (and fit_rules.json) is never baked in: mount it and set FIT_RULES_PATH.

# App Platform routes traffic to $PORT (8080 by default).
CMD ["sh", "-c", "uv run --no-sync fastapi run app/main.py --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers"]
