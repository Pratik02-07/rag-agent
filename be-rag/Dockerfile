# ==========================================
# Stage 1: Builder (Compiles & trims dependencies)
# ==========================================
FROM python:3.11-slim AS builder

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install build tools required if compiling packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./

# Keep required dependencies and package metadata for runtime scanning.
# Never mask an installation error with a best-effort cleanup command.
RUN pip install --no-cache-dir --no-compile -r requirements.txt && \
    pip check && \
    find /usr/local/lib/python3.11/site-packages -type d \( -name tests -o -name test \) -prune -exec rm -rf {} + && \
    find /usr/local/lib/python3.11/site-packages -name "*.py[co]" -delete

# ==========================================
# Stage 2: Runner (Clean minimal runtime)
# ==========================================
FROM python:3.11-slim AS runner

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Remove package trees from the base image so copied builder packages cannot leave stale metadata behind.
RUN rm -rf /usr/local/lib/python3.11/site-packages/setuptools \
      /usr/local/lib/python3.11/site-packages/setuptools-*.dist-info \
      /usr/local/lib/python3.11/site-packages/wheel \
      /usr/local/lib/python3.11/site-packages/wheel-*.dist-info \
      /usr/local/lib/python3.11/site-packages/jaraco \
      /usr/local/lib/python3.11/site-packages/jaraco.context-*.dist-info \
      /usr/local/lib/python3.11/site-packages/jaraco_context-*.dist-info

# Copy python libraries and binaries from builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Refresh setuptools and its vendored packages from the pinned requirements.
RUN pip install --no-cache-dir --no-compile --force-reinstall \
      setuptools==80.10.2 jaraco.context==6.1.0 wheel==0.46.2 && \
    python -c "from importlib.metadata import version; from pathlib import Path; root=Path('/usr/local/lib/python3.11/site-packages/setuptools/_vendor'); assert version('setuptools') == '80.10.2'; assert version('jaraco.context') == '6.1.0'; assert version('wheel') == '0.46.2'; assert (root/'jaraco_context-6.1.0.dist-info').exists(); assert (root/'wheel-0.46.3.dist-info').exists(); assert not (root/'jaraco.context-5.3.0.dist-info').exists(); assert not (root/'wheel-0.45.1.dist-info').exists()"

# Create a non-root user and ensure runtime directories exist
RUN useradd -m -u 1000 appuser && \
    mkdir -p /app/data /app/chroma && \
    chown -R appuser:appuser /app

# Copy application files (respecting .dockerignore)
COPY --chown=appuser:appuser . .

USER appuser

EXPOSE 5000

CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--timeout", "300", "app:app"]
