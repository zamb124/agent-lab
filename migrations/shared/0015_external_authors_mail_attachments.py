"""Внешние авторы интеграций и file_id вложений почты вместо ключей storage."""

depends_on = "0014_lead_requests"


def _string(name: str, *, primary_key: bool = False, length: int | None = None) -> dict[str, object]:
    column_type: dict[str, object] = {"kind": "string"}
    if length is not None:
        column_type["length"] = length
    return {
        "name": name,
        "column_type": column_type,
        "db_type": None,
        "nullable": False,
        "primary_key": primary_key,
        "unique": False,
        "default": None,
        "auto_increment": False,
        "max_length": length,
        "max_digits": None,
        "decimal_places": None,
    }


def upgrade(ctx):
    """Create the two tables and copy the KV rows."""
    ctx.create_table(
        "integration_external_authors",
        fields=[
            _string("mapping_id", primary_key=True, length=36),
            _string("company_id", length=64),
            _string("provider_id", length=64),
            _string("account_key", length=200),
            _string("external_user_id", length=200),
            _string("user_id", length=64),
        ],
        indexes=[
            {
                "name": "external_author_lookup_uidx",
                "fields": ["company_id", "provider_id", "account_key", "external_user_id"],
                "unique": True,
                "method": None,
            },
            {
                "name": "integration_external_authors_user_id_idx",
                "fields": ["user_id"],
                "unique": False,
                "method": None,
            },
        ],
    )
    ctx.create_table(
        "mail_attachment_files",
        fields=[
            _string("attachment_file_id", primary_key=True, length=36),
            _string("mailbox_binding_id", length=64),
            _string("mail_uid", length=512),
            {
                "name": "attachment_index",
                "column_type": {"kind": "big_integer"},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            _string("file_id", length=64),
        ],
        indexes=[
            {
                "name": "mail_attachment_lookup_uidx",
                "fields": ["mailbox_binding_id", "mail_uid", "attachment_index"],
                "unique": True,
                "method": None,
            },
        ],
    )
    ctx.execute(
        """
        INSERT INTO integration_external_authors (
            mapping_id, company_id, provider_id, account_key, external_user_id, user_id
        )
        SELECT
            gen_random_uuid()::text,
            split_part(rest, ':', 1),
            split_part(rest, ':', 2),
            split_part(rest, ':', 3),
            substring(
                rest from length(
                    split_part(rest, ':', 1) || ':' ||
                    split_part(rest, ':', 2) || ':' ||
                    split_part(rest, ':', 3) || ':'
                ) + 1
            ),
            value->>'user_id'
        FROM (
            SELECT
                substring(key from length('integration_ext_author:') + 1) AS rest,
                value
            FROM storage
            WHERE key LIKE 'integration_ext_author:%'
        ) AS src
        WHERE COALESCE(value->>'user_id', '') <> ''
        """
    )
    ctx.execute(
        """
        INSERT INTO mail_attachment_files (
            attachment_file_id, mailbox_binding_id, mail_uid, attachment_index, file_id
        )
        SELECT
            gen_random_uuid()::text,
            split_part(rest, ':', 1),
            split_part(rest, ':', 2),
            split_part(rest, ':', 3)::bigint,
            trim(both '"' from value::text)
        FROM (
            SELECT
                substring(key from length('mail_attachment:') + 1) AS rest,
                value
            FROM storage
            WHERE key LIKE 'mail_attachment:%'
        ) AS src
        WHERE trim(both '"' from value::text) <> ''
        """
    )
    ctx.execute(
        """
        DELETE FROM storage
        WHERE key LIKE 'integration_ext_author:%'
           OR key LIKE 'mail_attachment:%'
           OR key LIKE 'integration_oauth_state:%'
           OR key LIKE 'oauth_code:%'
           OR key LIKE 'mail:notify:%'
           OR key LIKE 'calendar:notify:%'
           OR key LIKE 'flows:email_trigger_fired:%'
           OR key = 'flows:testing_bundle_seed'
           OR key = 'docs_assistant_manifest:v1'
        """
    )


def downgrade(ctx):
    """Drop the two tables."""
    ctx.drop_table("mail_attachment_files")
    ctx.drop_table("integration_external_authors")
