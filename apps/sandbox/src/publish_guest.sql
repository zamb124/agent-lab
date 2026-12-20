INSERT INTO sandbox_guests
SELECT * FROM jsonb_populate_record(
    NULL::sandbox_guests, $1::jsonb || jsonb_build_object('updated_at', now())
)
ON CONFLICT (sandbox_guest_id) DO UPDATE SET
    catalog_id = excluded.catalog_id,
    language = excluded.language,
    invoke_kind = excluded.invoke_kind,
    invoke_argv = excluded.invoke_argv,
    invoke_listen_port = excluded.invoke_listen_port,
    git_url = excluded.git_url,
    source_sha = excluded.source_sha,
    image_digest = excluded.image_digest,
    image_bytes = excluded.image_bytes,
    build_status = excluded.build_status,
    build_error = NULL,
    updated_at = excluded.updated_at
WHERE sandbox_guests.company_id = excluded.company_id
