# syntax=docker/dockerfile:1
# Notification Service image
# Build context: the repository root (the folder that contains pad_2 and pad_3), e.g.
#   docker build -f pad_3/docker/notifications/Dockerfile -t learn-platform/notification-service:1.0 .
# Only the files whitelisted in Dockerfile.dockerignore (next to this file) are sent to the builder.

ARG PYTHON_IMAGE=python:3.12-slim

# ---------- Stage 1: install dependencies into an isolated virtualenv ----------
FROM ${PYTHON_IMAGE} AS builder
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
# Copied before the source code: this layer is rebuilt only when dependencies change.
COPY pad_3/docker/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt \
 && pip uninstall -y pip

# ---------- Stage 2: minimal runtime image ----------
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

# Unprivileged user with a fixed numeric UID (lets Kubernetes verify runAsNonRoot).
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
 && mkdir /data && chown app:app /data

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
# Code is owned by root and read-only for the app user; the shared package changes less often, so it goes first.
COPY pad_2/shared ./shared
COPY pad_2/services/notifications ./services/notifications

USER 10001:10001
EXPOSE 8000

# Used by Docker / Docker Compose; Kubernetes uses its own liveness/readiness probes.
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

# Exec form: uvicorn is PID 1 and receives SIGTERM directly for a graceful shutdown.
CMD ["uvicorn", "services.notifications.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
