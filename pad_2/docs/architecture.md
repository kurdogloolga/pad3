# Architecture and API boundaries

## Services and data ownership

| Service | Owns | Database |
|---|---|---|
| Auth | Accounts, password hashes, roles | `auth.db` |
| Users | Student profile | `users.db` |
| Courses | Course catalog and lessons | `courses.db` |
| Enrollments | Course registrations and event outbox | `enrollments.db` |
| Progress | Lesson completion | `progress.db` |
| Notifications | Delivered in-app notifications | `notifications.db` |

Each service is an independent FastAPI application with its own routes, configuration, logs, health endpoints, and persistent Docker volume. Settings are declared per service in `services/<name>/config.py` and validated at startup; an invalid value stops the service. The single root `Dockerfile` accepts a service build argument; it does not combine the applications into one process.

## Request and event flow

```text
Browser → Frontend (nginx, :3000) ── /api/ ──► API Gateway (:8000)
Client  ───────────────────────────────────────► API Gateway (:8000)

API Gateway → Auth / Users / Courses / Enrollments / Progress / Notifications

Enrollments ── REST ──► Courses
Progress ───── REST ──► Enrollments, Courses
Enrollments ── durable RabbitMQ event ──► Notifications
```

Enrollment first checks that the course exists. It then commits the enrollment and an `enrollment.created` outbox row in the same SQLite transaction. A background publisher sends pending rows to the durable `learn.events` topic exchange with publisher confirms. The notification consumer acknowledges a message only after storing it. Its unique event ID makes redelivery idempotent. If publication fails, the outbox row is retained and retried. An event that can never be processed (malformed JSON or missing fields) is moved to the durable `notification.events.dead` queue so that it does not block later events; transient failures are requeued.

The synchronous service calls use a three-second timeout by default (`HTTP_TIMEOUT_SECONDS`). The gateway applies rate limits, validates the bearer token (everything under `/api/` except registration and login), requires the administrator role for course changes, and aggregates five services in `GET /api/dashboard` with partial results on failure. It then forwards the original bearer token to services, which validate it again themselves. Internal calls forward the authenticated identity using a freshly signed, short-lived JWT.

## Web interface

The `frontend/` directory contains a dependency-free single-page application (HTML, CSS, JavaScript) served by nginx. It is a presentation layer only and is not counted as a business microservice. nginx serves the static files and reverse-proxies `/api/` to the gateway, so the browser uses a single origin and no CORS configuration is needed. The UI renders data through DOM APIs (never `innerHTML`), keeps the JWT in `sessionStorage`, signs the user out when the token expires or the API returns `401`, and polls the notification endpoint to show a badge for new notifications. nginx adds `Content-Security-Policy`, `X-Frame-Options`, and `X-Content-Type-Options` headers and exposes `/healthz` for container health checks.

## Authentication and authorization

- Public registration creates student accounts only.
- Login returns a one-hour HS256 bearer token.
- Course creation and editing require the administrator role.
- Lesson progress can be updated only by an enrolled student and only for a lesson that exists in the course (checked against the Course Service).
- Passwords use PBKDF2-HMAC-SHA256 with a random per-password salt.

Configure `JWT_SECRET`, `ADMIN_EMAIL`, and `ADMIN_PASSWORD` before starting the stack. The documented administrator address is syntactically valid for the email validator; replace the sample password for local use.

## Error behavior and observability

| Situation | HTTP response |
|---|---|
| Invalid request body or query | `422` (submitted values are not echoed back) |
| Missing course or lesson | `404` |
| Duplicate account or enrollment | `409` |
| Missing/invalid token | `401` |
| Insufficient permissions | `403` |
| Rate limit exceeded (gateway) | `429` with `Retry-After` |
| Unexpected error | `500` with a generic message |
| Database temporarily unavailable | `503` with a generic message |
| Dependent backend unavailable | `502` |
| Dependent backend timed out (gateway or service-to-service) | `504` |

Database error details are logged server-side with the service name and request ID, but never returned to the caller. All service logs — request logs, business events, the outbox publisher, the notification consumer and uvicorn messages — are single-line JSON with the UTC timestamp, service, level, request ID and message (request logs add the duration). The gateway forwards `X-Request-ID` to services, services forward it to the services they call, and the enrollment event carries it through RabbitMQ to the Notification Service.

## API reference

The gateway OpenAPI document and Swagger UI are available at `/openapi.json` and `/docs`. Each service also exposes its own OpenAPI document and `/docs` on the internal service port. The gateway routes calls as `/api/{service}/{service-path}`. See the endpoint table and example scenario in the root [README](../README.md).
