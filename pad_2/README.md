# Learn Platform — микросервисная образовательная платформа

Образовательная платформа: каталог онлайн-курсов с уроками, запись студентов, профили, отслеживание прогресса и уведомления. Состоит из шести backend-микросервисов, API Gateway и веб-интерфейса.

**Веб-интерфейс:** `http://localhost:3000` · **API Gateway и Swagger:** `http://localhost:8000/docs`.

### Возможности интерфейса

- **Студент:** регистрация и вход (с показом пароля и понятными сообщениями об ошибках), каталог с поиском и фильтрами «Все / Мои / Доступные», карточки курсов с прогрессом, страница курса с программой-аккордеоном, кнопкой «Продолжить» к следующему уроку и отметкой «Урок пройден — к следующему», раздел «Моё обучение» со статистикой, уведомления с индикатором новых и профиль.
- **Администратор:** раздел «Управление» со статистикой (курсы, уроки, курсы без уроков), создание курсов, редактирование названия и описания, добавление уроков прямо на странице курса.
- Адаптивная вёрстка (на телефоне — нижняя панель вкладок), светлая и тёмная тема по настройке системы, skeleton-загрузка, доступность с клавиатуры.

## Архитектура

```text
Клиент
  │ REST / Bearer JWT
  ▼
API Gateway (:8000)
  ├── Auth Service          — регистрация, вход, JWT
  ├── User Service          — профиль студента
  ├── Course Service        — каталог и управление курсами
  ├── Enrollment Service    — запись на курс, transactional outbox
  ├── Progress Service      — прогресс уроков
  └── Notification Service  — уведомления из RabbitMQ

Enrollment Service ── REST ──► Course Service
Progress Service ──── REST ──► Enrollment Service, Course Service
Enrollment outbox ── RabbitMQ ──► Notification Service

Каждый бизнес-сервис ──► собственная SQLite БД / Docker volume
```

Это шесть бизнес-микросервисов; gateway, веб-интерфейс (nginx) и инфраструктура в это число не входят. Веб-интерфейс — статическое приложение на чистом JavaScript без сборки: nginx раздаёт его и проксирует `/api/` на gateway, поэтому браузер работает с одним источником без CORS. Интерфейс строит страницы через DOM API (без `innerHTML`), хранит JWT только в `sessionStorage` и отдаётся с заголовками безопасности (CSP, `X-Frame-Options`, `nosniff`). Сервисы собраны из общего Dockerfile, но имеют отдельные приложения, конфигурацию, API, health checks и хранилища. SQLite выбрана для автономного запуска лабораторной без отдельного администратора БД; отдельные файлы и volumes сохраняют границы владения данными. Для production разумно заменить их отдельными PostgreSQL базами.

FastAPI выбран за REST/OpenAPI из коробки и простую независимую поставку. RabbitMQ обеспечивает асинхронную доставку событий: запись `enrollment.created` сначала фиксируется вместе с записью в outbox, затем фоновый publisher отправляет событие с подтверждением брокера. Consumer уведомлений повторно подключается при ошибках, а уникальный `event_id` защищает от дубликатов. HTTP используется для запросов, где вызывающему сервису нужен немедленный ответ.

## Запуск

Требуются Docker и Docker Compose.

```powershell
Copy-Item .env.example .env
# Перед запуском замените JWT_SECRET и ADMIN_PASSWORD в .env.
docker compose up --build
```

Веб-интерфейс будет доступен на `http://localhost:3000`. Gateway — на `http://localhost:8000`; Swagger UI — `http://localhost:8000/docs`, OpenAPI JSON — `http://localhost:8000/openapi.json`. RabbitMQ Management UI — `http://localhost:15672` (учётные данные из `.env`). Проверка готовности gateway: `GET /ready`; отдельные сервисы также предоставляют `GET /health` и `GET /ready`. Дополнительные материалы по устройству и запуску находятся в [docs/architecture.md](docs/architecture.md) и [infrastructure/README.md](infrastructure/README.md).

При первом запуске Auth Service создаёт администратора из `ADMIN_EMAIL` и `ADMIN_PASSWORD`. Значения по умолчанию предназначены только для локальной разработки — задайте собственный пароль до запуска. Секрет `JWT_SECRET` должен содержать не менее 16 символов и быть одинаковым у сервисов, проверяющих токены.

### Отдельная конфигурация и запуск одного сервиса

У каждого сервиса свой `config.py` и `.env.example` в `services/<имя>/`. Обязательные параметры — `DB_PATH` и `JWT_SECRET` (не короче 16 символов): без них сервис не запускается и сообщает, какой параметр неверен. `LOG_LEVEL` (по умолчанию `INFO`) есть у всех сервисов, `DB_TIMEOUT_SECONDS` (по умолчанию 2) — у всех сервисов с БД.

| Сервис | Собственные параметры |
|---|---|
| Auth | `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `TOKEN_TTL_SECONDS` |
| Users, Courses | только общие обязательные |
| API Gateway (без `DB_PATH`) | `RATE_LIMIT_PER_MINUTE`, `AUTH_RATE_LIMIT_PER_MINUTE`, `UPSTREAM_TIMEOUT_SECONDS`, `DASHBOARD_TIMEOUT_SECONDS`, `TRUSTED_PROXY_HOST`, `*_SERVICE_URL` |
| Enrollments | `COURSE_SERVICE_URL`, `HTTP_TIMEOUT_SECONDS`, `OUTBOX_POLL_SECONDS`, `OUTBOX_BATCH_SIZE`, `RABBITMQ_*` |
| Progress | `ENROLLMENT_SERVICE_URL`, `COURSE_SERVICE_URL`, `HTTP_TIMEOUT_SECONDS` |
| Notifications | `CONSUMER_RETRY_SECONDS`, `NOTIFICATIONS_LIMIT`, `RABBITMQ_*` |

Один сервис в Docker, без остальных:

```powershell
docker compose up --build --no-deps course-service
```

Один сервис без Docker (из корня проекта; порты: auth 8001, users 8002, courses 8003, enrollments 8004, progress 8005, notifications 8006):

```powershell
Copy-Item services/courses/.env.example services/courses/.env
python -m uvicorn services.courses.app:app --port 8003 --env-file services/courses/.env
```

### Функции API Gateway

| Функция | Реализация |
|---|---|
| Routing | `/api/{service}/{path}` → соответствующий сервис |
| Authentication | Проверка JWT; без действительного токена открыты только регистрация и вход, остальные `/api/*` возвращают `401`, не доходя до сервисов |
| Authorization | Изменение курсов и уроков — только роль `admin`, иначе `403` |
| Rate limiting | 300 запросов в минуту на пользователя, 20 в минуту на IP для входа и регистрации; при превышении `429` и `Retry-After` |
| Aggregation | `GET /api/dashboard` собирает данные пяти сервисов; при сбое части из них возвращает остальное и `unavailable_services` |
| Logging | JSON-логи с `X-Request-ID`, отказы и сбои сервисов |

Сервисы проверяют токен и права повторно, поэтому защита не зависит только от gateway. Счётчики лимитов хранятся в памяти одного процесса gateway; при нескольких экземплярах их нужно вынести в Redis.

## API

Все пути ниже вызываются через gateway. Защищённые маршруты требуют заголовок `Authorization: Bearer <access_token>`.

| Метод | Путь | Назначение | Доступ |
|---|---|---|---|
| `POST` | `/api/auth/register` | Регистрация студента | Открытый |
| `POST` | `/api/auth/login` | Получить JWT | Открытый |
| `GET` | `/api/auth/me` | Проверить текущую учётную запись | Авторизованный |
| `GET`, `PUT` | `/api/users/profiles/me` | Получить / изменить свой профиль | Авторизованный |
| `GET` | `/api/courses/courses` | Список курсов | Авторизованный |
| `GET` | `/api/courses/courses/{course_id}` | Информация о курсе | Авторизованный |
| `GET` | `/api/courses/courses/{course_id}/lessons` | Уроки курса | Авторизованный |
| `POST` | `/api/courses/courses/{course_id}/lessons` | Добавить урок | Администратор |
| `POST` | `/api/courses/courses` | Создать курс | Администратор |
| `PATCH` | `/api/courses/courses/{course_id}` | Изменить курс | Администратор |
| `POST` | `/api/enrollments/enrollments` | Записаться на курс | Авторизованный |
| `GET` | `/api/enrollments/enrollments` | Мои записи | Авторизованный |
| `PUT` | `/api/progress/progress` | Отметить урок завершённым | Записанный студент |
| `GET` | `/api/progress/progress/{course_id}` | Прогресс по курсу | Авторизованный |
| `GET` | `/api/dashboard` | Профиль, курсы с прогрессом и уведомления одним запросом (агрегация) | Авторизованный |
| `GET` | `/api/notifications/notifications/me` | Мои уведомления | Авторизованный |
| `GET` | `/health` | Работает ли gateway | Открытый |
| `GET` | `/ready` | Готовность всех сервисов | Открытый |

У каждого backend-сервиса есть собственный OpenAPI (`/docs`) внутри Docker-сети. Gateway публикует общую документацию и проксирует остальные методы сервиса через `/api/{service}/{service-path}`.

Примеры запросов и ответов:

```http
POST /api/auth/login
{"email": "student@example.com", "password": "student-password"}

200 OK
{"access_token": "eyJ...", "token_type": "bearer", "expires_in": 3600}
```

```http
POST /api/enrollments/enrollments
Authorization: Bearer <access_token>
{"course_id": 1}

201 Created
{"id": 1, "user_id": "a1d2...", "course_id": 1, "created_at": "2026-01-01 10:00:00"}
```

```http
GET /api/courses/courses/999
Authorization: Bearer <access_token>

404 Not Found
{"detail": "Course not found"}
```

### Проверка через Swagger UI

Откройте `http://localhost:8000/docs` (странице нужен интернет: файлы Swagger UI загружаются с CDN; сама спецификация `/openapi.json` доступна без него). У запросов в Swagger теперь указаны JSON-поля, примеры, ответы и ожидаемые ошибки.

1. Выполните `POST /api/auth/register`: нажмите **Try it out**, укажите email и пароль длиной от 8 символов, затем **Execute**.
2. Выполните `POST /api/auth/login` с теми же данными. Скопируйте `access_token` из **Server response**.
3. Нажмите **Authorize**, вставьте токен студента без слова `Bearer` и подтвердите. Теперь можно выполнять запросы для авторизованного студента.
4. Для создания курса сначала выполните `POST /api/auth/login` с `ADMIN_EMAIL` и `ADMIN_PASSWORD` из `.env`, скопируйте новый `access_token` и снова нажмите **Authorize**, чтобы заменить токен на токен администратора.
5. Выполните `POST /api/courses/courses` с названием и описанием курса. Запомните `id` из ответа и добавьте урок: `POST /api/courses/courses/{course_id}/lessons` (запомните `id` урока). Затем нажмите **Authorize** и верните токен студента.
6. Выполните `POST /api/enrollments/enrollments`, указав `course_id`, затем `PUT /api/progress/progress` с `course_id`, `lesson_id` и `completed: true`.
7. Через несколько секунд выполните `GET /api/notifications/notifications/me`. В ответе должно появиться уведомление о записи на курс.
8. Чтобы проверить права доступа, замените токен администратора на токен студента и попробуйте создать курс: запрос должен завершиться ответом `403`.

После каждого запроса смотрите HTTP-код и тело ответа в секции **Server response**. Ошибки авторизации, валидации и конфликты тоже отображаются там.

## Пример сценария

1. Зарегистрировать студента: `POST /api/auth/register` с `{"email":"student@example.com","password":"student-password"}`.
2. Войти как студент через `POST /api/auth/login`; использовать возвращённый `access_token`.
3. Войти как администратор (данные из `.env`) и создать курс: `POST /api/courses/courses` с `{"title":"Основы Python","description":"Первый курс"}`.
4. Записать студента: `POST /api/enrollments/enrollments` с `{"course_id":1}` и токеном студента.
5. Проверить прогресс: `PUT /api/progress/progress` с `{"course_id":1,"lesson_id":"1","completed":true}` (`lesson_id` — id существующего урока курса; уроки добавляет администратор через `POST /api/courses/courses/1/lessons`).
6. После обработки RabbitMQ проверить `GET /api/notifications/notifications/me`.

## Ошибки, безопасность и наблюдаемость

- Невалидные данные возвращают `422`, отсутствующие ресурсы — `404`, повторная регистрация/запись — `409`, ошибки аутентификации/прав — `401`/`403`.
- Ответ `422` перечисляет неверные поля, но не повторяет присланные значения (например, пароль). `/ready` возвращает `503`, если база не читается. Ошибки самого nginx (`413`, `502`, `504`) тоже приходят в JSON.
- Ошибки SQLite (в том числе блокировка дольше `DB_TIMEOUT_SECONDS`) возвращают `503` с общим сообщением; подробности остаются только в сервисном логе. Gateway и сервисы, вызывающие другие сервисы, возвращают `504` при timeout и `502` при недоступности зависимого сервиса; все межсервисные HTTP-вызовы имеют ограниченный timeout. Отметка прогресса по несуществующему уроку возвращает `404`.
- Непредвиденная ошибка возвращает `500` с общим JSON-сообщением, traceback остаётся только в логе. Числа вне допустимого диапазона, `null` и строки из одних пробелов отклоняются с `422`.
- Событие RabbitMQ, которое невозможно обработать (не JSON или нет обязательных полей), переносится в очередь `notification.events.dead` и не блокирует остальные; временные сбои (например, БД) приводят к повторной доставке.
- Пароли хранятся как PBKDF2-HMAC-SHA256 хэши с индивидуальной случайной солью. JWT подписывается HS256, действует один час; публичная регистрация всегда создаёт роль `student`.
- Сервисы проверяют JWT независимо от gateway. Данные профилей, курсов, записей, прогресса, уведомлений и учётных записей принадлежат разным хранилищам.
- Все логи сервисов (HTTP-запросы, бизнес-события, фоновые outbox-publisher и consumer, сообщения uvicorn) выводятся в JSON с полями `timestamp`, `service`, `level`, `request_id`, `message`. Gateway передаёт `X-Request-ID` в сервисы, сервисы — в зависимые сервисы, а Enrollment Service кладёт его в событие RabbitMQ, поэтому одну операцию можно проследить через все сервисы, включая Notification Service.
- Не публикуйте `.env` и не используйте локальные секреты по умолчанию в реальных средах.

## Тесты

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
```
