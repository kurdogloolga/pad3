# Лабораторная работа №3. Docker и Kubernetes

Приложение из лабораторной №2 (**Learn Platform** — шесть бизнес-микросервисов, API Gateway, веб-интерфейс и RabbitMQ) контейнеризировано оптимизированными Dockerfile, проверено в Docker Compose и развёрнуто в Kubernetes (Minikube).

Код сервисов не копируется и не изменяется: образы собираются из исходников [`../pad_2`](../pad_2). В этой папке находятся только файлы контейнеризации и развёртывания.

## Структура

```text
.github/workflows/lab3-ci.yml   # CI (в корне репозитория, рядом с pad_2 и pad_3)
pad_3/
├── README.md
├── docker-compose.yml          # вся система одной командой
├── .env.example                # шаблон секретов (.env не попадает в Git)
├── docker/                     # Dockerfile + .dockerignore для каждого сервиса
│   ├── requirements.txt        # runtime-зависимости (без pytest)
│   ├── gateway/        Dockerfile, Dockerfile.dockerignore
│   ├── auth/           Dockerfile, Dockerfile.dockerignore
│   ├── users/          ...
│   ├── courses/
│   ├── enrollments/
│   ├── progress/
│   ├── notifications/
│   └── frontend/       Dockerfile, Dockerfile.dockerignore, nginx.conf
├── k8s/
│   ├── namespace.yaml
│   ├── configmaps/             # common-config + отдельный ConfigMap каждого сервиса
│   ├── secrets/                # secret.yaml.example (шаблон); secret.yaml генерируется из .env
│   ├── storage/                # PersistentVolumeClaim для SQLite каждого сервиса
│   ├── deployments/            # Deployment каждого сервиса, gateway и frontend
│   ├── statefulsets/           # RabbitMQ
│   └── services/               # Kubernetes Service для каждого компонента
└── scripts/
    ├── create-secret.ps1       # .env -> k8s/secrets/secret.yaml
    ├── deploy-minikube.ps1     # сборка, загрузка образов в Minikube, kubectl apply
    └── smoke-test.ps1          # сквозная проверка API (Compose и Kubernetes)
```

## Архитектура в Kubernetes

```text
                         Namespace: learn-platform
 Браузер ──► Service frontend (NodePort 30000) ──► Pod frontend (nginx)
                                                        │ /api/
 Клиент ───► Service gateway (NodePort 30080) ◄─────────┘
                    │  балансирует между репликами gateway (2 → 3)
                    ▼
     ┌──────────────┬──────────────┬───────────────┬──────────────┬─────────────────┐
     ▼              ▼              ▼               ▼              ▼                 ▼
 auth-service  user-service  course-service  enrollment-service progress-service notification-service
 (ClusterIP)   (ClusterIP)   (ClusterIP, ×2) (ClusterIP)        (ClusterIP)      (ClusterIP)
     │              │              │               │   │            │                 ▲
   PVC auth      PVC user      PVC course     PVC enrollment       PVC progress        │
                                                   │                                  │
                                                   └──► rabbitmq (StatefulSet + PVC) ─┘

 ConfigMap common-config + <service>-config  → обычные настройки (env)
 Secret learn-secrets                       → JWT_SECRET, ADMIN_PASSWORD, RABBITMQ_USER/PASSWORD
```

Сервисы обращаются друг к другу только по именам Kubernetes Service (`http://course-service:8000`, `rabbitmq`), а не через `localhost`.

## 1. Dockerfile

Для каждого сервиса свой Dockerfile в `docker/<сервис>/`. Контекст сборки — корень репозитория (папка, где лежат `pad_2` и `pad_3`), чтобы брать код из лабораторной №2 без копирования.

| Требование | Как выполнено |
|---|---|
| Небольшой размер image | Базовый `python:3.12-slim`; multi-stage: зависимости ставятся в virtualenv на этапе `builder`, в итоговый образ копируется только он. `pip` удалён, кеш pip не сохраняется, `pytest` не устанавливается (`docker/requirements.txt`). В образ попадает только код своего сервиса и `shared`. Frontend — `nginx-unprivileged:alpine` (~74 MB). |
| `.dockerignore` | `Dockerfile.dockerignore` рядом с каждым Dockerfile — это Dockerfile-специфичный `.dockerignore` (BuildKit использует его вместо общего, когда несколько образов собираются из одного контекста). Работает по белому списку: `*`, затем `!pad_2/shared/`, `!pad_2/services/<сервис>/`. Исключены `.env`, `*.db`, `__pycache__`. |
| Кеширование слоёв | Сначала копируется `requirements.txt` и ставятся зависимости, затем `shared`, последним — код сервиса. Изменение кода не пересобирает слой с зависимостями; все семь Python-образов используют одни и те же базовые слои. |
| Нет секретов в image | Секреты передаются только переменными окружения в момент запуска (Compose — из `.env`, Kubernetes — из Secret). `.env` исключён из контекста сборки. |
| Не от root | Пользователь `app` с фиксированным UID 10001 (`USER 10001:10001`); код принадлежит root и доступен только на чтение. Каталог `/data` для SQLite принадлежит `app`. nginx работает от UID 101 на порту 8080. |
| Корректный CMD | Exec-форма `CMD ["uvicorn", "services.auth.app:app", ...]`: uvicorn — PID 1 и сам получает `SIGTERM`, поэтому корректно завершается. Есть `HEALTHCHECK` для Docker. |

Отличие от лабораторной №2: там один общий Dockerfile, запуск от root и `pytest` в образе. Лабораторная №2 оставлена без изменений.

Пример ручной сборки одного образа (из корня репозитория):

```powershell
docker build -f pad_3/docker/auth/Dockerfile -t learn-platform/auth-service:1.0 .
```

## 2. Docker Compose

```powershell
cd pad_3
Copy-Item .env.example .env      # затем замените значения в .env
docker compose up --build
```

- Веб-интерфейс: `http://localhost:3000`; Gateway и Swagger: `http://localhost:8000/docs`; RabbitMQ UI: `http://localhost:15672`.
- Секреты обязательны (`${JWT_SECRET:?...}`): без `.env` Compose не запустится, значений по умолчанию для паролей в файле нет.
- Контейнеры запускаются с `read_only: true`, `cap_drop: ALL`, `no-new-privileges`, с лимитами CPU/памяти; gateway стартует только после того, как все сервисы стали `healthy`.

Проверка всего сценария (регистрация, вход, права, курс, урок, запись, прогресс, уведомление через RabbitMQ, dashboard):

```powershell
.\scripts\smoke-test.ps1
```

> Запускайте команды из обычного PowerShell/терминала VS Code. В Git Bash путь начинается с `c:\` (маленькая буква диска), и Docker Compose 5 на Windows ошибочно просит `--allow=fs.read=...`.

## 3. Kubernetes

### Deployments

У каждого backend-сервиса, gateway и frontend есть Deployment (`k8s/deployments/`). В каждом указаны:

- **image** `learn-platform/<сервис>:1.0` с `imagePullPolicy: IfNotPresent` (образы загружаются в Minikube, тег не `latest`);
- **replicas**: gateway — 2, course-service — 2, остальные — 1 (см. «Масштабирование»);
- **containerPort** 8000 (frontend — 8080);
- **environment variables** — `envFrom` из ConfigMap и `secretKeyRef` из Secret;
- **resources** — requests/limits;
- **health checks** — `livenessProbe` и `readinessProbe`;
- **securityContext** — `runAsNonRoot`, `readOnlyRootFilesystem`, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`.

Сервисы с SQLite хранят базу в отдельном PersistentVolumeClaim (`k8s/storage/`), поэтому данные не теряются при пересоздании Pod'а. Для них выбрана стратегия `Recreate`, чтобы при обновлении в базу не писали два процесса. RabbitMQ развёрнут как StatefulSet: ему нужен постоянный hostname (`rabbitmq-0`) и собственный том.

### Services

| Service | Тип | Порт | Назначение |
|---|---|---|---|
| `auth-service`, `user-service`, `course-service`, `enrollment-service`, `progress-service`, `notification-service` | ClusterIP | 8000 | Внутренние вызовы: `http://<имя>:8000` |
| `gateway` | NodePort 30080 | 8000 | Вход в API снаружи кластера |
| `frontend` | NodePort 30000 | 80 → 8080 | Веб-интерфейс |
| `frontend-pods` | Headless | 8080 | Gateway доверяет `X-Real-IP` только от nginx (`TRUSTED_PROXY_HOST`) |
| `rabbitmq` | ClusterIP | 5672, 15672 | Брокер сообщений и его UI |

### ConfigMap и Secret

- `common-config` — общие параметры: `LOG_LEVEL`, `DB_TIMEOUT_SECONDS`, `HTTP_TIMEOUT_SECONDS`, `RABBITMQ_HOST` и адреса всех сервисов (`*_SERVICE_URL`).
- `<сервис>-config` — параметры конкретного сервиса: `DB_PATH`, `TOKEN_TTL_SECONDS`, лимиты gateway, параметры outbox и т. д.
- `learn-secrets` — `JWT_SECRET`, `ADMIN_PASSWORD`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD`. В Git лежит только шаблон `k8s/secrets/secret.yaml.example`. Настоящий `secret.yaml` генерирует `scripts/create-secret.ps1` из `.env`, и он указан в `.gitignore`.

### Health checks

Каждый сервис из лабораторной №2 уже имеет `GET /health` (процесс жив) и `GET /ready` (база SQLite читается).

| Компонент | livenessProbe | readinessProbe |
|---|---|---|
| 6 бизнес-сервисов | `GET /health` | `GET /ready` |
| gateway | `GET /health` | `GET /health`* |
| frontend | `GET /healthz` | `GET /healthz` |
| rabbitmq | TCP 5672 | `rabbitmq-diagnostics ping` |

\* `/ready` gateway проверяет сразу все шесть сервисов и отвечает `503`, если хотя бы один недоступен. Если использовать его для readiness, падение одного сервиса убрало бы из балансировки все Pod'ы gateway, и всё API стало бы недоступно. Готовность каждого сервиса проверяет его собственная readinessProbe.

### Resource limits

Значения подобраны по фактическому потреблению (`docker stats` в Compose): Python-сервис в простое занимает около 40–55 MiB, gateway около 50 MiB, RabbitMQ около 165 MiB, nginx около 11 MiB.

| Компонент | requests CPU / RAM | limits CPU / RAM |
|---|---|---|
| бизнес-сервисы | 50m / 64Mi | 500m / 256Mi |
| gateway | 100m / 96Mi | 500m / 256Mi |
| frontend | 25m / 16Mi | 200m / 64Mi |
| rabbitmq | 100m / 192Mi | 1 / 512Mi |

## 4. Запуск в Minikube

Требуются Docker Desktop, `kubectl` и Minikube (`winget install Kubernetes.minikube`).

> Если PowerShell пишет `running scripts is disabled on this system`, один раз разрешите запуск локальных скриптов для своего пользователя (права администратора не нужны):
> `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

```powershell
minikube start --driver=docker --cpus=4 --memory=3072
cd pad_3
Copy-Item .env.example .env          # если ещё не создан; заполните значения
.\scripts\deploy-minikube.ps1
```

Скрипт выполняет:

1. `docker compose build` — сборка образов;
2. `minikube image load learn-platform/<сервис>:1.0` — загрузка образов в Minikube;
3. `scripts/create-secret.ps1` — генерация `k8s/secrets/secret.yaml` из `.env`;
4. `kubectl apply -f k8s/namespace.yaml` и `kubectl apply -R -f k8s/`;
5. ожидание готовности всех Deployment.

Чтобы не указывать namespace в каждой команде:

```powershell
kubectl config set-context --current --namespace=learn-platform
```

Доступ снаружи (в отдельных окнах терминала, окна должны оставаться открытыми):

```powershell
kubectl port-forward service/gateway 8080:8000     # API:  http://localhost:8080/docs
kubectl port-forward service/frontend 3001:80      # UI:   http://localhost:3001
```

Можно также выполнить `minikube service frontend -n learn-platform`: команда откроет браузер через туннель к NodePort.

## 5. Демонстрация на защите

```powershell
# 1. Pod'ы, Services, Deployments
kubectl get pods -o wide
kubectl get services
kubectl get deployments
kubectl get configmaps,secrets,pvc

# 2. Логи
kubectl logs deployment/gateway
kubectl logs -l app=course-service --prefix --tail=20

# 3. Работа API (при запущенном port-forward на 8080)
.\scripts\smoke-test.ps1 -BaseUrl http://localhost:8080

# 4. Масштабирование
kubectl scale deployment gateway --replicas=3
kubectl get pods -l app=gateway -w           # третья реплика появляется и становится Ready (Ctrl+C)
kubectl get deployment gateway

# 5. Балансировка: запросы к course-service распределяются между его двумя Pod'ами
.\scripts\smoke-test.ps1 -BaseUrl http://localhost:8080
kubectl logs -l app=course-service --prefix --tail=50 | Select-String '"GET /courses'

# 6. Восстановление
kubectl get pods -l app=auth-service
kubectl delete pod <имя-pod-auth-service>
kubectl get pods -l app=auth-service         # Deployment сразу создаёт новый Pod взамен удалённого
# данные не потеряны: SQLite лежит в PVC, вход администратора и созданные курсы по-прежнему работают

# Вернуть исходное число реплик
kubectl scale deployment gateway --replicas=2
```

Результат проверки (Minikube v1.39.0, Kubernetes v1.37.0): все 11 Pod'ов `Running` без перезапусков, `smoke-test.ps1` проходит все шаги, gateway масштабируется до 3/3 реплик, удалённый Pod заменяется новым за несколько секунд с сохранением данных, запросы распределяются между репликами course-service.

Остановить и удалить всё:

```powershell
kubectl delete namespace learn-platform    # удаляет все ресурсы, включая тома с данными
minikube stop
```

## 6. CI: GitHub Actions

Workflow [`.github/workflows/lab3-ci.yml`](../.github/workflows/lab3-ci.yml) лежит в корне репозитория (рядом с `pad_2` и `pad_3`). Он запускается при каждом push и pull request, затрагивающем `pad_2/`, `pad_3/` или сам workflow; вручную — кнопкой **Run workflow** (`workflow_dispatch`).

```text
lint ──┐
       ├──► compose      (Docker Compose: сборка, запуск, smoke-тест)
tests ─┘
       └──► kubernetes   (Minikube: deploy, smoke-тест, масштабирование, восстановление)
```

| Job | Что проверяет |
|---|---|
| `lint` | hadolint — все Dockerfile без предупреждений; kubeconform — все манифесты из `k8s/` соответствуют схемам Kubernetes; `docker compose config` — корректность compose-файла |
| `tests` | Unit-тесты приложения (`pytest` из лабораторной №2) |
| `compose` | `docker compose up --build --wait` — все контейнеры становятся `healthy`; ни один контейнер не работает от root (`id -u` ≠ 0); `scripts/smoke-test.ps1` проходит полный сценарий API |
| `kubernetes` | Поднимает Minikube, собирает образы внутри него, создаёт Secret через `scripts/create-secret.ps1`, применяет `k8s/`, ждёт готовности всех Deployment; smoke-тест через Service `gateway`; `kubectl scale` до 3 реплик с проверкой `readyReplicas = 3`; удаляет Pod и проверяет, что создан новый; повторный smoke-тест подтверждает, что данные сохранились в PVC. При ошибке выводит `describe` и логи всех Pod'ов |

Секреты репозитория не нужны: каждый запуск генерирует свои случайные пароли (`openssl rand`) в `.env`, поэтому в Git и в логах настоящих паролей нет. Скрипты `scripts/*.ps1` работают и в Windows PowerShell 5.1, и в PowerShell 7 на Linux-раннере.

Результаты: вкладка **Actions** репозитория → запуск **Lab 3 CI**.

## Масштабирование и ограничения

- **gateway** не хранит состояние, поэтому масштабируется свободно (2 → 3 реплики). Service `gateway` распределяет между ними запросы. Счётчики rate limit хранятся в памяти каждой реплики (как описано в лабораторной №2); в production их следует вынести в Redis.
- **course-service** работает в 2 репликах: в Minikube один узел, оба Pod'а открывают один файл SQLite на одном томе, а блокировки SQLite защищают запись.
- Остальные сервисы с SQLite работают в одной реплике. Для масштабирования нескольких узлов SQLite нужно заменить на PostgreSQL (как отмечено в лабораторной №2), а тома — на ReadWriteMany или отдельную БД.
