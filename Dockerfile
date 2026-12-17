# mmm-tool web UI.
#   docker build -t mmm-tool .
#   docker run --init -p 8501:8501 -v mmm-data:/app/data -v mmm-outputs:/app/outputs mmm-tool
# See "Deploying for a team" in README.md.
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
RUN uv sync --frozen --no-dev

# Streamlit settings, example configs and demo data; the app resolves configs/, data/ and
# outputs/ from the working directory (/app).
COPY .streamlit ./.streamlit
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
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"

CMD ["mmm-tool", "ui", "--headless", "--port", "8501"]
