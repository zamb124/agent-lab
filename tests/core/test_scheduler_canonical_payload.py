"""Нормализация kwargs платформенных расписаний."""

from core.scheduler.service import SchedulerService


def test_canonical_payload_sets_authoritative_schedule_task_id_and_company() -> None:
    payload = SchedulerService._canonical_payload(
        {
            "schedule_task_id": "stale-id",
            "company_id": "wrong-company",
            "system_task": "marker",
        },
        company_id="system",
        schedule_task_id="authoritative-id",
    )
    assert payload == {
        "system_task": "marker",
        "schedule_task_id": "authoritative-id",
        "company_id": "system",
    }
