# mmm-tool web UI.
#   docker build -t mmm-tool .
#   docker run --init -p 8501:8501 -v mmm-data:/app/data -v mmm-outputs:/app/outputs mmm-tool
# See "Deploying for a team" in README.md.

# --- 1. Build the React web UI -------------------------------------------------------------
FROM node:24-slim AS web
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
# vite.config.ts writes the build to ../src/mmm_tool/web
RUN npm run build

# --- 2. Python app serving the API and the built UI ---------------------------------------
FROM python:3.13-slim

# Pinned to the uv version the lockfile was made with.
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.13 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependencies first (cached layer; only rebuilt when the lockfile changes).
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# Then the project itself.
COPY README.md LICENSE ./
COPY src ./src
COPY --from=web /build/src/mmm_tool/web ./src/mmm_tool/web
RUN uv sync --frozen --no-dev

# Example configs and demo data; the app resolves configs/, data/ and outputs/ from the
# working directory (/app).
COPY configs ./configs
COPY data ./data

# Run as an unprivileged user that owns the writable folders.
RUN useradd --create-home --uid 1000 mmm \
    && mkdir -p /app/outputs /app/data/uploads \
    && chown -R mmm:mmm /app/data /app/outputs
USER mmm

VOLUME ["/app/data", "/app/outputs"]
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/api/status', timeout=4)"

CMD ["mmm-tool", "ui", "--headless", "--host", "0.0.0.0", "--port", "8501"]
