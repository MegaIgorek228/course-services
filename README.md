# Course Service · лабораторные 1–8

Сервис курсов, заданий, сдач и оценок. Исходный REST-контракт: [openapi.yaml](course-service/openapi.yaml), живая схема и формы запросов: http://127.0.0.1:8000/docs. Каталоги остальных сервисов не нужны для запуска.

## Как показать продукт

На работающем стенде из каталога `course-service` выполните
`uv run --locked python -m examples.product --pause`. Для запуска с нуля сначала
выполните `uv run --locked python -m examples.demo` с запущенным Docker Desktop.
Сценарий создаёт курс, активирует его, выдаёт задание, дважды отправляет одну
сдачу с тем же ключом и показывает полученную студентом оценку. В паузе
откройте напечатанные ссылки. Enter удалит созданный курс с его учебными
данными. События и квитанции сохраняются. Без --pause очистка выполняется сразу.

### Как проходит POST /api/v1/submissions

1. При запуске src/main.py вызывает create_app из src/web/app.py. Приложение
   подключает маршруты, а при запросе correlation устанавливает X-Request-ID.
2. src/web/api.py связывает маршрут с submission_create. FastAPI проверяет
   SubmissionCreate из src/core/contracts.py, Idempotency-Key и зависимость
   Student из src/web/security.py. cases открывает SqlUnitOfWork.
3. src/core/usecases.py → Courses.create проверяет квитанцию, существование
   задания и число попыток конкретного студента. Повтор возвращает прежний
   результат, изменённое тело с прежним ключом даёт 409.
4. src/db/store.py → SqlRepository.save сохраняет запись и вызывает flush.
   Сдача, событие submission.created и квитанция фиксируются вместе
   в SqlUnitOfWork.__aexit__. Клиент получает 201 и JSON с ID сдачи.
5. Позже src/tasks.py → publish_batch вызывает src/db/outbox.py → deliver.
   Обработчик записывает сообщение по ID события в Redis через HSETNX.

### Пирамида тестов

Каждому тесту назначен один маркер pytest. Команды выполняются из course-service.

| Команда | Что проверяет |
| --- | --- |
| `uv run --locked python -m pytest -q -m unit` | Правила и проверки с подменёнными зависимостями |
| `uv run --locked python -m pytest -q -m integration` | Связи компонентов, включая SQLite, Redis и HTTP-клиент |
| `uv run --locked python -m pytest -q -m system` | Полный сценарий через два HTTP-сервера |

Для подсчёта без запуска выполните `uv run --locked python -m pytest --collect-only -q`.
Полный сквозной показ в Docker Compose дополнительно выполняется в CI.

## ЛР8 · запуск и демонстрация

Требуются Docker с Linux-контейнерами, Compose v2+ и uv. Из корня:

```powershell
cd course-service
uv sync --locked --python 3.14
uv run --locked python -m examples.demo
```

Команда собирает course-service/koleukho:20261219, создаёт временные ключи
в окружении дочерних процессов, запускает проект courses-lab08, проверяет
UID 10001, 16 операций, вебхук, кеш и фактическую доставку course.deleted.
Оставляет стенд на http://127.0.0.1:8000/docs. Повторный запуск меняет ключи
демонстрационного API. Собственные данные стенда хранятся в именованных томах.
При занятом порте задайте COURSE_PORT. Для остановки из каталога course-service
в PowerShell без повторной передачи ключей:

```powershell
docker ps --filter label=com.docker.compose.project=courses-lab08 -q | ForEach-Object { docker stop $_ }
```

### Показ на работающем стенде

```powershell
uv run --locked python -m examples.show
docker logs --tail 6 courses-lab08-worker-1
docker ps --filter label=com.docker.compose.project=courses-lab08
```

Сценарий создаёт отдельный курс, выводит DRAFT MISS → DRAFT HIT →
PATCH ACTIVE → ACTIVE MISS и удаляет курс. Токен создаётся внутри API.
В журнале worker через 10 секунд виден результат обработки очереди.

### Реализация и проверки

- src/web/security.py → require проверяет подпись, срок, UUID и роль.
  tests/test_access.py вызывает зависимость отдельно, включая случаи 401 и 403.
- tests/test_cache.py → redis_url поднимает временный Redis через Testcontainers,
  если не задан TEST_REDIS_URL. Для полного прогона нужен Docker.
- tests/test_live_http.py → exercise вызывается на локальных HTTP-процессах
  и из examples/demo.py на Compose. examples/storage.py имитирует доступность
  файла по UUID, фактического скачивания архива нет.
- Dockerfile разделяет установку зависимостей и запуск. В финальном образе
  только окружение приложения, код и файлы для запуска и миграций.
  .dockerignore ограничивает контекст сборки. Значения ключей не встраиваются.
- docker-compose.yml объединяет пять сервисов в сети backend. Только API
  публикует порт на loopback. SQLite доступна API и worker через том sqlite.
  Redis хранит кеш и inbox в БД 0, очередь в БД 1. Beat запускает задачи.
- .github/workflows/ci.yml запускает проверки в Ubuntu и затем examples.demo
  со сборкой образа и E2E. При покрытии src ниже 75% проверка завершается ошибкой.

```powershell
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src tests examples migrations generated
uv run --locked python -m pytest -q --cov=src --cov-fail-under=75
```

## ЛР7 · Redis и очередь задач

В каталоге course-service выполните `uv sync --locked` и `uv run alembic upgrade head`.
Для локального стенда запустите `docker run --rm -d -p 127.0.0.1:6379:6379 redis:7-alpine`.
Во всех трёх терминалах PowerShell задайте адреса через окружение.

```powershell
$env:REDIS_URL="redis://127.0.0.1:6379/0"
$env:BROKER_URL="redis://127.0.0.1:6379/1"
```

Запустите по одному процессу на терминал в следующем порядке.

1. `uv run celery -A src.tasks:app worker --pool=solo -l INFO`
2. `uv run celery -A src.tasks:app beat -l INFO`
3. `uv run uvicorn src.main:app`

**Чтение.** В src/web/api.py откройте course_get, затем src/core/cache.py → read_card.
Кешируется публичная карточка курса по UUID. Два одинаковых GET с CACHE_ENABLED=false
дают BYPASS и два чтения репозитория. С пустым кешем и CACHE_ENABLED=true первый
GET даёт X-Cache MISS и одно чтение, второй даёт HIT без SQL. TTL задаётся
CACHE_TTL (60 секунд). PATCH и DELETE удаляют карточку после commit.
WATCH защищает от записи старой копии при параллельной инвалидации.
Без REDIS_URL или при недоступности Redis читаем SQLite. При сбое удаления
старая копия может прожить до истечения TTL.

**Лимит.** check_rate атомарно увеличивает счётчик IP и назначает время жизни
при первом запросе. Для GET карточек допускается RATE_LIMIT=60 за RATE_WINDOW=60 секунд,
затем 429. Ноль отключает лимит. При сбое Redis лимит временно пропускает запросы.
Отключение кеша не отключает лимит.

**Фон.** Единственный периодический процесс Beat каждые 10 секунд ставит courses.publish
в очередь. Worker обрабатывает до 25 записей Outbox по порядку, включая накопившиеся
после остановки. src/tasks.py → publish_batch → src/db/outbox.py.
Учебный получатель хранит тип события и ID объекта в Redis hash course:inbox.
HSETNX с ID события не создаёт дубликат при сбое после публикации до SQL commit.
Временные ошибки соединения или БД дают до трёх повторов через 1, 2, 4 секунды
на один запуск. Следующий проход снова подберёт неподтверждённые записи.
Очистку кеша и счётчиков выполняет Redis по TTL. Для учебного inbox нет автоочистки.

**Проверка.** `uv run python -m pytest tests/test_cache.py -q` проверяет автономный
режим и лимит повторов. Для проверки реального Redis задайте TEST_REDIS_URL
с адресом отдельного тестового экземпляра. test_redis_workflow сравнивает
число чтений, TTL, инвалидацию, 429 и повторную обработку тех же ID.

## Что показать на защите

Ветки `lab-01` … `lab-08` содержат последовательные версии. Для демонстрации первых шести работ достаточно `lab-06`. Команды ниже выполняются из `course-service` и используют временные базы, не затрагивая рабочие данные.

- **3 · API.** `uv run --locked python -m pytest -q tests/test_live_http.py`: два локальных HTTP-сервера, 16 операций из OpenAPI, выдача оценки и получение артефакта после уведомления.
- **4 · Архитектура.** От маршрута в `src/web/api.py` перейти в `src/core/usecases.py` и порт `UnitOfWork`. Показать, что операция и исходящее событие откатываются вместе: `uv run --locked python -m pytest -q tests/test_storage.py`.
- **5 · БД.** Показать ER-диаграмму ниже, миграцию и сравнение N+1: 5 запросов против 2 для тех же четырёх заданий. `uv run --locked python -m pytest -q tests/test_workflow.py::test_migration_roundtrip tests/test_storage.py::test_query_count_and_rollback`.
- **6 · Интеграции.** `uv run --locked python -m pytest -q tests/test_artifacts.py tests/test_workflow.py::test_contract_lifecycle`: отказ/задержка хранилища, ограничение параллельности, повтор запроса, размыкание цепи, подпись, защита от дубля и подмены.

Здесь реально запускаются FastAPI и SQLite. Внешнее хранилище играет локальный HTTP-стенд. Kafka, настоящий Keycloak, PostgreSQL и BFF по gRPC в демонстрацию не входят.

## Запуск (Windows / PowerShell)

Из корня проекта, с установленным uv:

```powershell
cd course-service
uv sync --locked --python 3.14
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Заполни в локальном `.env` разные случайные значения для `JWT_SECRET` и `WEBHOOK_SECRET`; генератор: `uv run python -c "import secrets; print(secrets.token_hex(32))"`. Без ключей публичные GET работают, защищённые операции выключены. Не коммить `.env`.

```powershell
uv run alembic upgrade head
uv run uvicorn src.main:app --host 127.0.0.1 --port 8000
```

Второй терминал из `course-service`: `uv run python -m pytest -q`. Для учебной проверки подписи создай токен: `uv run python -m examples.issue_token admin 12345678-1234-4234-8234-123456789abc`. Для остальных сценариев замени роль на `professor` или `student`. Этот локальный HS256-режим не проверяет токены реального Keycloak. В Swagger нажми Authorize и вставь токен. POST создания курса, задания и сдачи принимают UUID в `Idempotency-Key`: повтор с тем же телом возвращает исходный ответ, с другим телом даёт 409. GET передаёт `X-Request-ID` в ответ, как и остальные методы. Минимальный пример тела курса:

```json
{"title":"Введение в Python","teacher_id":"12345678-1234-4234-8234-123456789abc"}
```

Сценарий полностью, включая даты, лимит попыток одного студента, артефакты и оценку: [test_workflow.py](course-service/tests/test_workflow.py).

## ЛР 4 · ADR: границы и паттерны

MVC разделяет модель, представление и контроллер; MVP/MVVM удобнее при наличии интерактивного клиентского представления. Чистая архитектура отделяет правила от фреймворков, но набор отдельных классов на каждый запрос здесь избыточен. Выбрана слоистая архитектура с портами (идея hexagonal): маршруты FastAPI разбирают HTTP, `Courses` проверяет правила, `Repository` и `UnitOfWork` задают границу хранения. Фабрика `create_app` собирает приложение; Adapter преобразует ответы HTTP-хранилища в результат/ошибку предметной области. Сценарий можно вызвать с подменным репозиторием без сервера и SQL.

Одна изменяющая операция = одна транзакция, включая строку `outbox` и, когда нужен, идемпотентный ответ. Ошибка откатывает всё. SQLite берёт слот писателя до чтения счётчика попыток. Для исходящих событий есть `src.db.outbox.deliver`: реплей неподтверждённых записей одним процессом, отметка только после подтверждения подписчика. Семантика at-least-once: сбой после публикации допускает повтор, получатель сверяет ID. Брокер Kafka целевой системы не разворачивается в лабораторной.

## ЛР 5 · хранение

![Сущности, типы и связи](course-service/docs/er.svg)

Курс → задания → сдачи: 1:N; сдача → отзыв: 1:0..1, уникальный внешний ключ. Внешние ID преподавателя и студента принадлежат службе идентификации. Outbox и квитанции переживают перезапуск, не каскадируют при удалении агрегата. БД по умолчанию: локальная SQLite, асинхронный драйвер aiosqlite. В этой реализации поддерживается SQLite. Миграция 0001 фиксирует схему. На **пустой учебной копии** можно выполнить `uv run alembic downgrade base`, затем `uv run alembic upgrade head`; downgrade удаляет таблицы. Тест миграций делает этот цикл в отдельном временном файле. Тест N+1 на четырёх курсах с заданиями считает SELECT через событие SQLAlchemy: ручной цикл даёт 5, загрузка `selectinload` даёт 2 при тех же данных.

## ЛР 6 · HTTP и доставка событий

В лабораторной единственный исходящий HTTP-клиент обращается к настроенному адресу хранилища артефактов: GET с `submission_id` проверяет наличие файла перед возвратом сохранённой ссылки. Пользовательские URL не запрашиваются. В целевой схеме возможны HTTP-запросы к серверу идентификации (ключи) и хранилищу учебных материалов; здесь ключ локальный, ссылка на материалы лишь хранится. BFF → Course Service по gRPC, команды/результаты проверок и плагиата через Kafka не превращены в HTTP-зависимости.

Для стенда в отдельном терминале: `uv run uvicorn examples.unstable:app --host 127.0.0.1 --port 8090`. Направь `ARTIFACTS_ORIGIN` на этот адрес. Стенд из задания намеренно имитирует сбои, не выставляй его наружу. На один GET: ограниченная очередь ожидания слота → проверка circuit breaker → таймаут попытки → повторы только для транспортных ошибок, 408/429/500/502/503/504 с экспоненциальной задержкой. 404 означает отсутствие, прочие ошибки 4xx не повторяются. После серии неудачных запросов цепь временно открывается, затем пропускает одну пробу. Все числа настраиваются в `.env.example`. Тесты запускают реальный отдельный процесс, проверяют задержку, HTTP-ошибки, неполное тело, оборванный поток; отдельно сравнивают конкурентные обращения с лимитом 2.

Входящий POST `/api/v1/webhooks/artifacts` принимает JSON с `submission_id` и `artifacts_url`. Отправитель берёт UUID события (`X-Event-ID`), Unix-время в секундах (`X-Timestamp`) и передаёт в `X-Signature` hex HMAC-SHA256 от `timestamp.event_uuid.` + **точных байт** JSON. Ключ — `WEBHOOK_SECRET`. При отсутствии подтверждения отправитель повторяет с тем же ID и свежей подписью. Приложение проверяет подпись и окно времени, затем атомарно записывает изменение, событие и квитанцию. Повтор безопасен даже после перезапуска, подмена тела отклоняется. Успешный ответ означает, что транзакция сохранена. Готовый пример подписи — в тесте сценария выше.
