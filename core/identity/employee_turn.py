"""Адресованная реплика. Шина несёт только ссылку на временные данные."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field, model_validator

from core.clients.redis_client import RedisClient

EMPLOYEE_CALL_PREFIX = "sync-call:"
EMPLOYEE_ADDRESSED = "sync/call/employee_addressed"
TURN_TTL = 120
MAX_MEETING_NOTES = 8
MAX_NOTE_CHARS = 4096
_EMPLOYEE_INBOX_RUN_NAMESPACE = uuid.UUID("7f37f6f4-d7a4-4db4-9a91-66e302a4f9d1")


def employee_admission_key(company_id: str, call_id: str, employee_user_id: str) -> str:
    return f"sync:employee:{company_id}:{call_id}:{employee_user_id}"


def employee_inbox_task_id(event_id: str, employee_user_id: str) -> str:
    """Deterministic logical task id входящего platform event для inbox dedupe."""
    return str(uuid.uuid5(_EMPLOYEE_INBOX_RUN_NAMESPACE, f"{event_id}:{employee_user_id}"))


class EmployeeTurnRef(BaseModel):
    turn_id: str = Field(pattern="^[a-f0-9]{32}$")

    def key(self, company_id: str) -> str:
        return f"employee-turn:{company_id}:{self.turn_id}"


class EmployeeSpeech(BaseModel):
    """A single verified microphone. Speech alone has no recipient or execution authority."""

    speaker_user_id: str = Field(min_length=1)
    participant_sid: str = Field(min_length=1)
    track_sid: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=4096)


class EmployeeTurn(EmployeeTurnRef, EmployeeSpeech):
    call_id: str = Field(min_length=1)
    admission_id: str = Field(min_length=1)
    employee_user_id: str = Field(min_length=1)
    notes: list[EmployeeSpeech] = Field(default_factory=list, max_length=MAX_MEETING_NOTES)

    @model_validator(mode="after")
    def validate_notes(self) -> EmployeeTurn:
        if sum(len(note.text) for note in self.notes) > MAX_NOTE_CHARS:
            raise ValueError("Meeting notes exceed the turn budget")
        return self

    async def reserve(self, redis: RedisClient, company_id: str) -> bool:
        """Publish once. The receipt outlives the payload consumed by the Flows inbox."""
        key = self.key(company_id)
        reserved = await redis.eval(
            """
            if redis.call('get', KEYS[1]) ~= ARGV[1]
                or redis.call('exists', KEYS[2], KEYS[3]) ~= 0 then
                return 0
            end
            redis.call('set', KEYS[2], ARGV[2], 'EX', ARGV[3])
            redis.call('set', KEYS[3], '1', 'EX', ARGV[4])
            return 1
            """,
            3,
            employee_admission_key(company_id, self.call_id, self.employee_user_id),
            key,
            f"{key}:sent",
            self.admission_id,
            self.model_dump_json(),
            TURN_TTL,
            TURN_TTL * 2,
        )
        return reserved == 1

    async def claim(self, redis: RedisClient, company_id: str, raw: str) -> bool:
        """Consume exactly the checked payload while the original admission is live."""
        claimed = await redis.eval(
            """
            if redis.call('get', KEYS[1]) ~= ARGV[1] or redis.call('get', KEYS[2]) ~= ARGV[2] then
                return 0
            end
            return redis.call('del', KEYS[1])
            """,
            2,
            self.key(company_id),
            employee_admission_key(company_id, self.call_id, self.employee_user_id),
            raw,
            self.admission_id,
        )
        return claimed == 1

    @property
    def task_id(self) -> str:
        return employee_inbox_task_id(self.turn_id, self.employee_user_id)

    @property
    def context_id(self) -> str:
        return f"{EMPLOYEE_CALL_PREFIX}{self.call_id}:{self.admission_id}"
