# Deploy scripts

## Обслуживание диска узла

Из корня репозитория запустите `bash deploy/scripts/node-disk.sh` с одной из команд.

| Команда | Действие |
|---|---|
| `preview` | Показывает кандидатов на очистку, объём журналов и сводку Docker. Работает без установки. |
| `audit` | Ищет задания создания дампов в cron, systemd и Kubernetes, а также файлы на корневой ФС вне слоёв контейнеров. |
| `install` | Устанавливает или обновляет обработчик на master и включает `linnex-node-disk.timer`. |
| `run` | Запускает установленный обработчик через systemd и ждёт завершения. |
| `status` | Показывает свободное место, следующее срабатывание и результат последнего запуска. |

Таймер работает каждый час с задержкой до пяти минут и догоняет пропущенный запуск после перезагрузки. После правок обработчика повторите `install`, затем `run`, `status` и `make k8s-health`.

- Дампы производственных баз запрещены. Обработчик определяет том PostgreSQL по активной заявке и удаляет все штатные дампы из каталога `backups` на томе и каталогов `/root/backups`, `/root/backups/platform`, `/root/agent-lab-backups`. Он пропускает символические ссылки, незавершённые файлы и запись под блокировкой. PGDATA и рабочие файлы Redis остаются на месте.
- Через семь дней без изменений истекает срок хранения установочных архивов, сборок и проверочных файлов Sandbox. Обработчик сохраняет действующий SDK, программы и последний комплект для отката. Во время установки очистка Sandbox пропускается.
- Для архивов journald действует предел 1 ГиБ. Активные журналы могут увеличить общий объём. Из кэша сборок Docker исключаются записи, использованные за последние семь дней.
- Для образов MicroK8s применяется `release_cache.py`. Защищены используемые образы и три последних тега каждого релизного репозитория вместе со ссылками на их содержимое. Очистка пропускается при изменении списка кандидатов.

Проверка логики на изолированных файлах доступна через `bash deploy/scripts/test-node-disk.sh`. Нужен локальный образ `agentlab-postgres:local`.

## Redis observability

Мониторинг Redis — Grafana dashboard **Redis** (папка Platform). Метрики пишет idle-задача `redis_inventory_tick` каждые 15 мин (structured logs в Loki).

Панели: `used_memory`, `DBSIZE` db0/db1, `XLEN` TaskIQ streams, ключи без TTL, top prefixes, `platform_schedules`.

Retention в коде:

- TaskIQ streams — `TasksConfig.stream_maxlen_by_queue` в `create_broker()`
- `platform_schedules:*` — GC `platform_schedules_gc_tick` (cron `0 4 * * *`)
- Доменные ключи — обязательный TTL в `RedisClient.set()`

## Алерт памяти Redis pod (>75% limit)

Grafana Explore (kube-state-metrics / cAdvisor):

```promql
container_memory_working_set_bytes{namespace="platform",pod="redis-0",container="redis"}
/
container_spec_memory_limit_bytes{namespace="platform",pod="redis-0",container="redis"}
> 0.75
```

Helm: `maxmemory 3gb` + `allkeys-lru` в StatefulSet.

## Два Redis URL

| DB | ENV | Назначение |
|----|-----|------------|
| 0 | `DATABASE__REDIS_URL` | Доменный кэш, session lock, presence |
| 1 | `TASKS__BROKER_URL` | TaskIQ streams, results, `platform_schedules` |
