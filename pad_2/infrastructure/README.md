# Local infrastructure

The deployment definition is the root [`docker-compose.yml`](../docker-compose.yml). It starts the web frontend, API gateway, six business services, and RabbitMQ. Every business service has a dedicated named volume for its SQLite database; RabbitMQ state is persisted in its own volume. The gateway and each service are built from the shared root [`Dockerfile`](../Dockerfile) using the `SERVICE_PATH` build argument; the frontend has its own [`Dockerfile`](../frontend/Dockerfile).

1. Copy [`.env.example`](../.env.example) to `.env`.
2. Set a private `JWT_SECRET` (at least 16 characters) and a non-default `ADMIN_PASSWORD`.
3. Run `docker compose up --build` from the project root.
4. Open the web interface at `http://localhost:3000`. API documentation is at `http://localhost:8000/docs`; check gateway readiness at `http://localhost:8000/ready`.

The Compose file supplies service URLs, database paths, and broker credentials via environment variables. RabbitMQ's management UI is exposed on port `15672`; use the configured broker credentials. Do not commit `.env` or use the sample credentials outside local development.
