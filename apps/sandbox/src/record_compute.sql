INSERT INTO spans (
    span_id, trace_id, operation_name, event_type, kind, service_name, status,
    company_id, user_id, namespace, start_time, end_time, duration_ms, attributes, events
) VALUES (
    $1, $2, 'sandbox.compute', 'sandbox.compute', 'INTERNAL', 'sandbox', $3,
    $4, $5, $6, now() - $7::bigint * INTERVAL '1 microsecond', now(), $7::bigint / 1000, $8, '[]'::jsonb
)
