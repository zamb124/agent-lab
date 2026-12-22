"""Единая топология TaskIQ платформы.

Очередь определяет имя брокера, точку входа воркера и модули задач.

- ``wire_worker(queue)`` — создаёт брокер очереди через ``create_broker`` и
  импортирует её impl-модули. Вызывается из ``worker.py``.
- ``wire_brokers()`` — брокеры всех очередей (HTTP scheduler API для kick).
- ``wire_all()`` — брокеры и impl-задачи всех очередей (процесс scheduler).

HTTP-продюсеры сюда не заходят: они делают ``enqueue(SPEC, ...)``, где брокер
очереди создаётся kick-only лениво, а SPEC берётся из declaration-модуля
(``apps/<svc>/tasks/task_names.py``, flows — ``apps/flows/src/tasks/task_names.py``,
sync — ``apps/sync/realtime/task_names.py``).
"""

from __future__ import annotations

from taskiq_redis import RedisStreamBroker

from apps.worker_manifest import WORKERS
from core.tasks.autodiscover import import_task_modules
from core.tasks.broker import create_broker
from core.tasks.registry import queue_broker

# push_notification_tasks биндит задачи и idle, и a2a_push: оба брокера
# регистрируются до импорта модуля.
_IMPORT_BROKERS: dict[str, tuple[str, ...]] = {
    "idle": ("idle", "a2a_push"),
    "a2a_push": ("idle", "a2a_push"),
}


def _ensure_broker(queue: str) -> RedisStreamBroker:
    if queue not in WORKERS:
        raise ValueError(f"unknown queue {queue!r}")
    existing = queue_broker(queue)
    if existing is not None:
        if not isinstance(existing, RedisStreamBroker):
            raise RuntimeError(f"queue broker {queue!r} is not RedisStreamBroker")
        return existing
    return create_broker(queue_name=queue, service_name=WORKERS[queue].service)


def wire_brokers() -> None:
    """Зарегистрировать брокеры всех очередей (без impl-задач)."""
    for queue in WORKERS:
        _ = _ensure_broker(queue)


def wire_worker(queue: str) -> RedisStreamBroker:
    """Создать брокер очереди и зарегистрировать её impl-задачи."""
    if queue not in WORKERS:
        raise ValueError(f"wire_worker: unknown queue {queue!r}")
    for required in _IMPORT_BROKERS.get(queue, (queue,)):
        _ = _ensure_broker(required)
    _ = import_task_modules(WORKERS[queue].modules)
    return _ensure_broker(queue)


def wire_all() -> None:
    """Зарегистрировать брокеры и impl-задачи всех очередей (scheduler-процесс)."""
    wire_brokers()
    for worker in WORKERS.values():
        _ = import_task_modules(worker.modules)


__all__ = ["wire_all", "wire_brokers", "wire_worker"]
