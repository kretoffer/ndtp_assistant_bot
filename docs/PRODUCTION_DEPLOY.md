# Production deployment

Runbook for deploying the Telegram bot to the VPS at `188.227.58.3`
(Ubuntu 26.04, 1 vCPU, 954 MiB RAM) through GitHub Actions, GHCR and the
restricted deploy gateway.

Проект работает через Long Polling: контейнер не публикует порты, Caddy и
открытие портов не нужны. Бот сам устанавливает исходящие соединения с
Telegram Bot API.

Основные параметры:

| Параметр | Значение |
|---|---|
| GitHub repository | `kretoffer/ndtp_assistant_bot` |
| GHCR image | `ghcr.io/kretoffer/ndtp_assistant_bot` |
| Tags | `latest`, полный Git SHA |
| Docker volume | `ndtp-assistant-bot-sqlite-data` (external) |
| База в контейнере | `/data/database.db` |
| Пользователь контейнера | `10001:10001` |
| Compose на VPS | `/opt/projects/ndtp_assistant_bot/compose.yaml` (root-owned) |
| Secrets на VPS | `/opt/secrets/ndtp_assistant_bot.env` (mode 600, root-owned) |
| Deploy user | `deploy`, только команда `deploy ndtp_assistant_bot` |

## 1. Локальная разработка

```bash
git clone https://github.com/kretoffer/ndtp_assistant_bot.git
cd ndtp_assistant_bot
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# заполнить BOT_TOKEN и ADMIN_ID
```

Запуск:

```bash
python main.py
```

Локально используются пути по умолчанию: `data/database.db`, `data/*.json`,
`logs/log`. Файлы `data/` и `logs/` не коммитятся.

Проверки перед пушем:

```bash
ruff check --no-fix .
pyright
```

## 2. Переменные окружения

| Переменная | Обязательна | Назначение | Локально | Контейнер |
|---|---|---|---|---|
| `BOT_TOKEN` | да | токен бота | `.env` | `/opt/secrets/ndtp_assistant_bot.env` |
| `ADMIN_ID` | да | Telegram ID администратора | `.env` | `/opt/secrets/ndtp_assistant_bot.env` |
| `GROQ_API_KEY` | нет | голосовые в текст | `.env` | `/opt/secrets/ndtp_assistant_bot.env` |
| `DB_PATH` | нет | путь к SQLite | `data/database.db` | `/data/database.db` |
| `DATA_DIR` | нет | каталог JSON-кэшей | `data` | `/data` |
| `LOG_PATH` | нет | файл логов | `logs/log` | `logs/log` (внутри контейнера) |
| `TZ` | нет | часовой пояс | системный | `Europe/Minsk` |

`DB_PATH` и `DATA_DIR` задаются в Compose (это не секреты). `TZ` важен:
ежедневная задача напоминаний запускается в 12:00 по локальному времени.

Реальный `BOT_TOKEN` не попадает ни в Git, ни в Dockerfile, ни в build args,
ни в логи GitHub Actions.

## 3. Docker image

Файл `Dockerfile`:

- базовый образ `python:3.13-slim-bookworm`, платформа `linux/amd64`;
- ставится `tzdata`, часовой пояс `Europe/Minsk`;
- зависимости ставятся отдельным слоем из `requirements.txt`;
- копируются только runtime-файлы (`main.py`, `config.py`, `database.py`,
  `logger.py`, `notify_users.py`, `handlers/`, `keyboards/`, `parser/`,
  `tools/`, `img/`);
- создаётся пользователь `app` с UID/GID `10001`;
- `STOPSIGNAL SIGTERM`, `CMD ["python", "-u", "main.py"]`;
- сборка падает, если в образ попал файл базы (`RUN ! find ...`).

`data/`, `logs/`, `.env`, база, WAL/SHM и бэкапы исключены через
`.dockerignore`.

Локальная сборка (нужен Docker daemon):

```bash
docker buildx build --platform linux/amd64 \
  -t ghcr.io/kretoffer/ndtp_assistant_bot:local .
```

Локальный запуск с имитацией production:

```bash
docker volume create ndtp-assistant-bot-sqlite-data-local
docker run --rm -it \
  -e BOT_TOKEN=... -e ADMIN_ID=... \
  -e DB_PATH=/data/database.db -e DATA_DIR=/data \
  -v ndtp-assistant-bot-sqlite-data-local:/data \
  --user 10001:10001 \
  ghcr.io/kretoffer/ndtp_assistant_bot:local
```

Для локального тома каталог `/data` нужно предварительно сделать доступным
для UID 10001 (`docker run --rm -v ...:/data alpine chown 10001:10001 /data`).

## 4. GHCR

При каждом push в `main` публикуются два тега:

```
ghcr.io/kretoffer/ndtp_assistant_bot:latest
ghcr.io/kretoffer/ndtp_assistant_bot:<full-git-sha>
```

Публикация выполняется встроенным `GITHUB_TOKEN` с правами
`contents: read`, `packages: write`. Пакет приватный.

Авторизация VPS (выполняет администратор, не `deploy`):

```bash
echo '<PAT с правом только read:packages>' | sudo docker login ghcr.io -u <github-user> --password-stdin
```

Токен хранится только в `/root/.docker/config.json` на VPS. Он не передаётся
в GitHub, не попадает в `.env` приложения и не используется для публикации.
Аккаунту, которому принадлежит PAT, должен быть разрешён доступ к приватному
пакету (владелец пакета или явно выданный доступ).

`write:packages` на сервере не нужен и не используется.

## 5. GitHub Actions

Файл `.github/workflows/deploy.yml`:

1. `pull_request` — только проверки: ruff, pyright, smoke-import без реального
   токена, smoke-тест экспорта/проверки SQLite. Деплой не выполняется.
2. `push` в `main` — проверки, сборка `linux/amd64`, публикация в GHCR с
   тегами `latest` и SHA, проверка образа (UID 10001, отсутствие базы).
3. Деплой — только при `PRODUCTION_DEPLOY_ENABLED == 'true'`.

Деплой выполняется по SSH под пользователем `VPS_USER` и вызывает ровно одну
команду:

```
deploy ndtp_assistant_bot
```

Ограничения соблюдены:

- GitHub-hosted runners;
- сборка не на VPS;
- `StrictHostKeyChecking=yes`, `IdentitiesOnly=yes`, `BatchMode=yes`,
  проверенный `known_hosts`;
- никаких SCP/SFTP и произвольных SSH-команд;
- `concurrency: production-deploy` без параллельных деплоев;
- Compose и секреты на VPS Actions не изменяет.

GitHub Secrets: `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, `VPS_KNOWN_HOSTS`.
GitHub Variable: `PRODUCTION_DEPLOY_ENABLED`.

`known_hosts` готовится администратором и копируется в Secret целиком:

```bash
ssh-keyscan -t ed25519 188.227.58.3
# либо взять уже проверленную строку из ~/.ssh/known_hosts
```

## 6. Подготовка VPS (выполняет администратор)

### 6.1. Secrets приложения

```bash
sudo install -d -m 700 -o root -g root /opt/secrets
sudo install -m 600 -o root -g root /dev/null /opt/secrets/ndtp_assistant_bot.env
sudo tee /opt/secrets/ndtp_assistant_bot.env >/dev/null <<'EOF'
BOT_TOKEN=<real token>
ADMIN_ID=<real admin id>
GROQ_API_KEY=<real key or empty>
EOF
sudo chmod 600 /opt/secrets/ndtp_assistant_bot.env
```

`DB_PATH`, `DATA_DIR` и `TZ` в этот файл не нужны: они заданы в Compose.

### 6.2. Compose

Скопировать `deploy/compose.production.example.yaml` на VPS и установить как
`/opt/projects/ndtp_assistant_bot/compose.yaml`:

```bash
sudo install -d -m 755 -o root -g root /opt/projects/ndtp_assistant_bot
sudo install -m 644 -o root -g root /tmp/compose.production.example.yaml \
  /opt/projects/ndtp_assistant_bot/compose.yaml
```

Файл остаётся root-owned. GitHub Actions его не читает и не перезаписывает.
Предполагается, что `deploy-gateway` использует именно этот каталог.

Проверка синтаксиса (не запускает контейнер):

```bash
sudo docker compose -f /opt/projects/ndtp_assistant_bot/compose.yaml config
```

### 6.3. Ограничения ресурсов

`mem_limit: 384m`, `cpus: 0.50`, `pids_limit: 100`. Значение памяти выбрано
выше 256 MiB из-за пиков `pdfplumber` при разборе PDF. Фактическое
потребление:

```bash
sudo docker stats --no-stream ndtp-assistant-bot
```

При OOM-убийстве (`exit code 137`) поднять лимит до `448m` или `512m` и
перезапустить через `deploy ndtp_assistant_bot`.

## 7. Перенос существующей SQLite-базы

Это одноразовая ручная операция. Она **не** выполняется через GitHub Actions.
До её завершения production-деплой должен быть выключен
(`PRODUCTION_DEPLOY_ENABLED` не равен `true`).

Используется отдельный external volume `ndtp-assistant-bot-sqlite-data`. База не
попадает ни в Git, ни в Docker image, ни в GHCR, ни в артефакты CI.

### 7.1. Остановить старый бот

Остановить бота на старом хостинге и убедиться, что он не будет перезапущен
супервизором/cron. Это нужно по двум причинам:

- после экспорта в базу не должны попасть новые записи;
- два polling-процесса конфликтуют за `getUpdates` и теряют обновления.

### 7.2. Скачать базу

Если база в WAL-режиме, скачивать нужно **все три файла**:

```
database.db
database.db-wal   (если существует)
database.db-shm   (если существует)
```

Потеря `-wal` означает потерю последних записей. Не переименовывать и не
открывать базу инструментами, которые могут её изменить.

### 7.3. Подготовить согласованную копию

Копия создаётся через SQLite Online Backup API (`Connection.backup()`): данные
из WAL попадают в копию, источник не изменяется. Выполнить на машине, где лежит
скачанная база:

```bash
mkdir -p backups/ndtp-assistant-bot-export
cd backups/ndtp-assistant-bot-export

python3 - <<'PY'
import hashlib
import json
import sqlite3
from pathlib import Path

source = Path("/path/to/database.db")
target = Path("database.db")

source_conn = sqlite3.connect(str(source), timeout=30)
target_conn = sqlite3.connect(str(target), timeout=30)
source_conn.backup(target_conn)
source_conn.close()
target_conn.close()

check = sqlite3.connect(str(target), timeout=30)
integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
foreign_keys = check.execute("PRAGMA foreign_key_check").fetchall()
counts = {
    table: check.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    for table in ("users", "subscriptions", "groups")
}
check.close()

assert integrity == "ok", integrity
assert foreign_keys == [], foreign_keys
digest = hashlib.sha256(target.read_bytes()).hexdigest()
Path("database.db.sha256").write_text(f"{digest}  database.db\n", encoding="ascii")
Path("manifest.json").write_text(
    json.dumps({"export": {"sha256": digest, "tables": counts}}, indent=2) + "\n",
    encoding="utf-8",
)
print("integrity_check:", integrity)
print("sha256:", digest)
print("counts:", counts)
PY
```

Если вместе с базой скачаны JSON-кэши парсера, положить их в подкаталог `data/`:

```bash
mkdir -p data
cp /path/to/data/*.json data/
```

`data/*.json` содержат ФИО из публичных списков: передаются только по SSH, не
публикуются и удаляются после импорта.

Собрать бандл:

```bash
cd ..
tar -C ndtp-assistant-bot-export -czf ndtp-assistant-bot-sqlite-bundle.tar.gz .
```

Записать выведенные `sha256` и счётчики в отчёт миграции. Содержимое записей
не выводится.

### 7.4. Передать на VPS

```bash
scp backups/ndtp-assistant-bot-sqlite-bundle.tar.gz admin@188.227.58.3:/tmp/
```

Используется административный SSH-доступ (`admin`), потому что пользователь
`deploy` не имеет доступа к Docker socket.

### 7.5. Проверить SHA-256 на сервере

```bash
ssh admin@188.227.58.3
sudo install -d -m 700 /tmp/ndtp-assistant-bot-import
sudo tar -xzf /tmp/ndtp-assistant-bot-sqlite-bundle.tar.gz \
  -C /tmp/ndtp-assistant-bot-import
cd /tmp/ndtp-assistant-bot-import
sha256sum -c database.db.sha256
```

Хэш на сервере должен совпасть с записанным локально.

### 7.6. Импортировать в Docker volume

Создать external volume и убедиться, что в нём ещё нет базы:

```bash
sudo docker volume inspect ndtp-assistant-bot-sqlite-data >/dev/null 2>&1 || \
  sudo docker volume create ndtp-assistant-bot-sqlite-data

sudo docker run --rm -v ndtp-assistant-bot-sqlite-data:/data \
  python:3.13-slim sh -c 'test ! -e /data/database.db'
```

Если последняя команда вернула ненулевой код, база уже есть: остановиться и
не перезаписывать данные.

Скопировать базу и кэши под `10001:10001`:

```bash
sudo docker run --rm \
  -v ndtp-assistant-bot-sqlite-data:/data \
  -v /tmp/ndtp-assistant-bot-import:/bundle:ro \
  python:3.13-slim sh -c '
    set -eu
    install -o 10001 -g 10001 -m 0640 /bundle/database.db /data/database.db
    if [ -d /bundle/data ]; then
        cp -a /bundle/data/. /data/
        chown -R 10001:10001 /data
    fi
    chown 10001:10001 /data
    chmod 0750 /data
  '
```

Проверить результат от имени `10001:10001` (целостность, счётчики, SHA-256 и
тест записи `BEGIN IMMEDIATE` / `ROLLBACK`, который не меняет данные):

```bash
sudo docker run -i --rm --user 10001:10001 \
  -v ndtp-assistant-bot-sqlite-data:/data \
  -v /tmp/ndtp-assistant-bot-import:/bundle:ro \
  python:3.13-slim python -B - <<'PY'
import hashlib
import json
import sqlite3
from pathlib import Path

db = Path("/data/database.db")
con = sqlite3.connect(str(db))
integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
foreign_keys = con.execute("PRAGMA foreign_key_check").fetchall()
counts = {
    table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    for table in ("users", "subscriptions", "groups")
}
con.execute("BEGIN IMMEDIATE")
con.execute("ROLLBACK")
con.close()

manifest = json.loads(Path("/bundle/manifest.json").read_text(encoding="utf-8"))
digest = hashlib.sha256(db.read_bytes()).hexdigest()
print("integrity_check:", integrity)
print("foreign_key_check:", len(foreign_keys))
print("counts:", counts)
print("sha256:", digest)
assert integrity == "ok"
assert foreign_keys == []
assert counts == manifest["export"]["tables"]
assert digest == manifest["export"]["sha256"]
PY
```

### 7.7. Сверить количество записей

Счётчики из локального отчёта и из вывода проверки в контейнере должны
совпадать для `users`, `subscriptions`, `groups`. Сами записи и Telegram ID не
выводятся.

Если счётчики или `integrity_check` не совпали, **не запускать бота**.
Повторить экспорт и импорт. Volume можно удалить только на этом этапе и
только вручную, после проверки, что в нём нет нужных данных:

```bash
sudo docker volume rm ndtp-assistant-bot-sqlite-data
```

Никогда не удалять volume после успешного запуска production.

### 7.8. Удалить временные файлы

```bash
sudo rm -rf /tmp/ndtp-assistant-bot-import /tmp/ndtp-assistant-bot-sqlite-bundle.tar.gz
```

## 8. Первый запуск production

Порядок обязателен.

1. Убедиться, что старый бот остановлен.
2. Импортировать базу (раздел 7) и проверить счётчики.
3. Создать `/opt/secrets/ndtp_assistant_bot.env` и
   `/opt/projects/ndtp_assistant_bot/compose.yaml` (раздел 6).
4. Выполнить вход в GHCR на VPS (раздел 4).
5. Сделать push в `main` при выключенном деплое. Проверки, сборка и
   публикация пройдут, job `deploy` завершится успешно с сообщением
   `Production deploy skipped`. Убедиться, что образ есть в GHCR:

   ```bash
   sudo docker pull ghcr.io/kretoffer/ndtp_assistant_bot:latest
   ```

6. Включить GitHub Variable `PRODUCTION_DEPLOY_ENABLED=true`.
7. Запустить workflow повторно (`workflow_dispatch`) или сделать новый push.
8. Проверить контейнер:

   ```bash
   sudo docker ps --filter name=ndtp-assistant-bot
   sudo docker logs --tail=100 ndtp-assistant-bot
   sudo docker exec ndtp-assistant-bot id
   sudo docker exec ndtp-assistant-bot python -B -c "
   import sqlite3
   c = sqlite3.connect('/data/database.db')
   print('integrity_check:', c.execute('PRAGMA integrity_check').fetchone()[0])
   print({t: c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0]
          for t in ('users', 'subscriptions', 'groups')})
   "
   ```

   Ожидается: пользователь `uid=10001`, `integrity_check: ok`, счётчики
   совпадают с записанными до миграции, в логах нет
   `Conflict: terminated by other getUpdates`.
9. Проверить бота в Telegram (команда `/start`), затем вывести старый хостинг
   из эксплуатации.

Пока импорт не завершён, включать `PRODUCTION_DEPLOY_ENABLED` нельзя:
внешний volume не создаётся автоматически, поэтому деплой без него упадёт,
но лучше не доводить до этого.

## 9. Постоянное хранение и обновления

Volume `ndtp-assistant-bot-sqlite-data` объявлен `external: true`. Это значит:

- `docker compose restart` сохраняет данные;
- `docker compose down` сохраняет данные;
- `docker compose pull` и `up -d` сохраняют данные;
- обновление image и пересоздание контейнера сохраняют данные;
- `docker compose down -v` не удаляет external volume;
- при отсутствии volume деплой завершается ошибкой, а не создаёт пустую базу.

Запрещено при обычном деплое:

```
docker compose down -v
docker volume rm ndtp-assistant-bot-sqlite-data
docker system prune --volumes
```

Обновление версии выполняется штатно: push в `main` или `workflow_dispatch`.
Gateway сам перезапускает один контейнер, второй экземпляр не создаётся.

## 10. Перезапуск и логи

Ручной перезапуск через штатный gateway (под пользователем `deploy`):

```bash
ssh deploy@188.227.58.3 deploy ndtp_assistant_bot
```

Администратором, если нужно только перезапустить существующий контейнер:

```bash
sudo docker restart ndtp-assistant-bot
```

Логи:

```bash
sudo docker logs -f --tail=200 ndtp-assistant-bot
sudo docker compose -f /opt/projects/ndtp_assistant_bot/compose.yaml ps
```

Docker Engine уже использует `local` logging driver с ротацией; отдельная
настройка логирования в Compose не задаётся. Приложение также пишет
`/app/logs/log` внутри контейнера (файл эфемерный, ротация 30 дней).

## 11. Неудачный деплой

- Если job `deploy` упал на SSH: новый образ остался в GHCR, работающий
  контейнер не изменился (gateway не выполнил `up`). Проверить
  `sudo docker ps` и логи, повторить `workflow_dispatch`.
- Если контейнер перезапускается: `sudo docker logs --tail=200 ndtp-assistant-bot`,
  проверить наличие `/data/database.db` и права, затем откатиться на
  предыдущий SHA.
- Если бот пишет `database is locked` или `unable to open database file`:
  проверить владельца `/data` и файла (`10001:10001`), не запускать второй
  экземпляр.
- Если после старта счётчики не совпадают с записанными до миграции:
  остановить контейнер, не запускать старый бот на той же базе, повторить
  импорт из бандла.

## 12. Откат на предыдущий image

Данные при откате не затрагиваются.

1. Взять предыдущий SHA из GHCR или из истории workflow.
2. Администратором изменить тег в `/opt/projects/ndtp_assistant_bot/compose.yaml`:

   ```yaml
   image: ghcr.io/kretoffer/ndtp_assistant_bot:<previous-sha>
   ```

3. Применить:

   ```bash
   sudo docker compose -f /opt/projects/ndtp_assistant_bot/compose.yaml pull bot
   sudo docker compose -f /opt/projects/ndtp_assistant_bot/compose.yaml up -d bot
   sudo docker logs --tail=100 ndtp-assistant-bot
   ```

4. Проверить `integrity_check` и счётчики.
5. Пока проблема не исправлена, выключить `PRODUCTION_DEPLOY_ENABLED`, иначе
   следующий push снова задеплоит `latest`.
6. После исправления вернуть тег `latest`.

Схема базы совместима в обе стороны: `init_db` только добавляет недостающие
колонки, старый код игнорирует лишние колонки. Деструктивных миграций нет.

## 13. Если база когда-либо попадёт в Git

Сейчас `data/` и `*.db` игнорируются, база не отслеживается. Если файл всё же
был закоммичен, не переписывать историю. Достаточно прекратить отслеживание:

```bash
git rm --cached data/database.db
git commit -m "Stop tracking the SQLite database"
```

После этого проверить, что файл остался на диске и попал в `.gitignore`.
Резервные копии и экспортированные копии в Git не добавлять.

## 14. Ограничения и что не проверено автоматически

- Сборка образа `linux/amd64` и импорт в тестовый volume проверялись локально
  до финального переименования сервиса. После переименования сборка и деплой
  проверяются в GitHub Actions и на VPS.
- Реальный импорт production-базы и SSH-деплой в этом репозитории не
  выполнялись.
- GitHub Secrets/Variables проверить из репозитория нельзя; список имён
  приведён в разделе 5.
- Сквозная проверка «обновление контейнера не теряет данные» выполняется на
  VPS командами из раздела 9; после первого деплоя сравнить счётчики до и
  после `down`/`up`.

## 15. Чек-лист первого запуска

- [ ] Старый бот остановлен.
- [ ] База скачана вместе с `-wal`/`-shm`, если они были.
- [ ] Копия создана через `Connection.backup()`, `integrity_check: ok`.
- [ ] SHA-256 и счётчики записаны в отчёт миграции.
- [ ] Бандл передан на VPS под `admin`, SHA-256 совпал.
- [ ] Импорт в volume выполнен, счётчики совпали с записанными.
- [ ] `/opt/secrets/ndtp_assistant_bot.env` создан с правами 600.
- [ ] `/opt/projects/ndtp_assistant_bot/compose.yaml` установлен, root-owned.
- [ ] GHCR login на VPS выполнен с токеном read:packages.
- [ ] Workflow опубликовал образ при выключенном деплое.
- [ ] Включён `PRODUCTION_DEPLOY_ENABLED=true`.
- [ ] Деплой прошёл, `docker ps` показывает один контейнер, UID 10001.
- [ ] Логи без ошибок, счётчики в базе не изменились.
- [ ] Временный бандл удалён с VPS.
