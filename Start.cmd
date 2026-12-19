@echo off
setlocal
cd /d "%~dp0"
set "COMPOSE_ARGS="
if exist course-service/.env set "COMPOSE_ARGS=--env-file course-service/.env"
for /f %%K in ('python -c "import secrets; print(secrets.token_hex(32))"') do set "JWT_SECRET=%%K"
for /f %%K in ('python -c "import secrets; print(secrets.token_hex(32))"') do set "WEBHOOK_SECRET=%%K"
if /i "%~1"=="stop" (docker compose %COMPOSE_ARGS% -p courses-lab08 stop & exit /b)
docker compose %COMPOSE_ARGS% -p courses-lab08 up -d --wait --no-recreate --pull never
