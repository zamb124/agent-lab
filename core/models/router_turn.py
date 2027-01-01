"""Private, read-only projection of explicit signed Router grants. Composite key in shared SQL."""

import json
from dataclasses import dataclass

from oxyde import execute_raw

from core.types import JsonObject, require_json_object


@dataclass(frozen=True, slots=True)
class RouterTurnPublication:
    release: str
    company_id: str
    target: str
    model_id: str | None

    @staticmethod
    async def free_model_version(provider: str, model: str) -> str | None:
        rows = await execute_raw(
            """SELECT router_free_model_version(m) AS version FROM ai_models m
               WHERE provider=$1 AND model_id=$2""",
            [provider, model], using="shared",
        )
        value = require_json_object(rows[0])["version"] if rows else None
        return value if isinstance(value, str) else None

    async def pending_stamp(self, free: JsonObject | None = None) -> str | None:
        rows = await execute_raw(
            """
            SELECT stamp::text AS stamp FROM (
                SELECT router_catalog_dependencies($1, array_remove(ARRAY[$2::text], NULL)) AS stamp
            ) s WHERE NOT EXISTS (
                SELECT FROM router_turn_publications p
                 WHERE p.company_id = $1 AND p.release = $3 AND p.target_id = $4 AND p.stamp = s.stamp
                   AND p.bindings#>'{chat/completions,free}' IS NOT DISTINCT FROM $5::text::jsonb
            )
            """,
            [self.company_id, self.model_id, self.release, self.target, json.dumps(free) if free else None], using="shared",
        )
        stamp = require_json_object(rows[0])["stamp"] if rows else None
        return stamp if isinstance(stamp, str) else None

    async def publish(
        self, stamp: str, *, selector: JsonObject, bindings: JsonObject, executor: str, project: str,
        delegates: list[JsonObject], resource: str, proof: str,
    ) -> bool:
        rows = await execute_raw(
            """
            INSERT INTO router_turn_publications AS p
                (release, company_id, target_id, model_id, stamp, selector, bindings,
                 executor, project_id, delegates, resource, readiness_proof)
            SELECT $1, $2, $3, $4, $5::text::jsonb, $6::text::jsonb, $7::text::jsonb,
                   $8, $9, $10::text::jsonb, $11, $12
             WHERE router_catalog_dependencies($2, array_remove(ARRAY[$4::text], NULL)) = $5::text::jsonb
            ON CONFLICT (release, company_id, target_id) DO UPDATE SET
                publication_id = gen_random_uuid(), stamp = excluded.stamp,
                selector = excluded.selector, bindings = excluded.bindings,
                delegates = excluded.delegates, readiness_proof = excluded.readiness_proof
             WHERE p.stamp IS DISTINCT FROM excluded.stamp
                OR p.bindings#>'{chat/completions,free}' IS DISTINCT FROM excluded.bindings#>'{chat/completions,free}'
            RETURNING target_id
            """,
            [self.release, self.company_id, self.target, self.model_id, stamp, json.dumps(selector),
             json.dumps(bindings), executor, project, json.dumps(delegates), resource, proof], using="shared",
        )
        return bool(rows)
