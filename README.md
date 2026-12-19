# Course Service

Сервис на FastAPI для управления курсами и заданиями для преподавателей и студентов.

## Запуск в Windows

Запустите Docker Desktop. При первом запуске выполните в PowerShell из корня проекта (нужны Python и uv):

```powershell
uv sync --project course-service --locked --python 3.14
docker pull redis:7-alpine
docker build -t course-service/koleukho:20261219 ./course-service
```

1. Запустите `Start.cmd` и дождитесь готовности сервисов.
2. Откройте `Tokens.cmd`. Нажмите `6` для [Swagger](http://127.0.0.1:8000/docs), затем `1` для копирования токена администратора.
3. Вставьте токен в **Authorize**. Для создания курса скопируйте `Idempotency-Key` клавишей `4`, а `teacher_id` — клавишей `5`.
