FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared /app/shared
ARG SERVICE_PATH
COPY ${SERVICE_PATH} /app/${SERVICE_PATH}
ENV SERVICE_PATH=${SERVICE_PATH}

EXPOSE 8000
# services/auth -> services.auth.app:app; exec lets uvicorn receive stop signals directly.
CMD ["sh", "-c", "exec uvicorn $(echo $SERVICE_PATH | tr / .).app:app --host 0.0.0.0 --port 8000 --no-access-log"]
