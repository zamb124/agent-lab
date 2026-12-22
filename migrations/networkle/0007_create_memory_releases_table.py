"""Auto-generated migration.

Created: 2026-12-14 10:35:11
"""

depends_on = "0006_agent_memory_occurred"


def upgrade(ctx):
    """Apply migration."""
    ctx.create_table(
        "memory_releases",
        fields=[
            {
                'name': 'release_id',
                'column_type': {
                    'kind': 'string',
                    'length': 160
                },
                'db_type': None,
                'nullable': False,
                'primary_key': True,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 160,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'publication_id',
                'column_type': {
                    'kind': 'string',
                    'length': 100
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 100,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'publisher_id',
                'column_type': {
                    'kind': 'string',
                    'length': 100
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 100,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'revision',
                'column_type': {
                    'kind': 'big_integer'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'title',
                'column_type': {
                    'kind': 'string',
                    'length': 160
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 160,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'description',
                'column_type': {
                    'kind': 'text'
                },
                'db_type': 'TEXT',
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'manifest',
                'column_type': {
                    'kind': 'json_binary'
                },
                'db_type': 'JSONB',
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'created_at',
                'column_type': {
                    'kind': 'date_time'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'withdrawn',
                'column_type': {
                    'kind': 'boolean'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': 'FALSE',
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            }
        ],
        indexes=[
            {
                'name': 'memory_releases_publisher_id_publication_id_idx',
                'fields': [
                    'publisher_id',
                    'publication_id'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.create_table(
        "memory_policies",
        fields=[
            {
                'name': 'namespace_id',
                'column_type': {
                    'kind': 'string',
                    'length': 210
                },
                'db_type': None,
                'nullable': False,
                'primary_key': True,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 210,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'company_id',
                'column_type': {
                    'kind': 'string',
                    'length': 100
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 100,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'namespace',
                'column_type': {
                    'kind': 'string',
                    'length': 100
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 100,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'read_only',
                'column_type': {
                    'kind': 'boolean'
                },
                'db_type': None,
                'nullable': False,
                'primary_key': False,
                'unique': False,
                'default': 'FALSE',
                'auto_increment': False,
                'max_length': None,
                'max_digits': None,
                'decimal_places': None
            }
        ],
    )
    ctx.execute("CREATE UNIQUE INDEX memory_policies_address ON memory_policies (company_id, namespace)")
    ctx.execute("CREATE UNIQUE INDEX memory_release_version ON memory_releases (publication_id, revision)")
    # Одна транзакционная граница даже для bulk, фонового разбора и переноса.
    ctx.execute("""
        CREATE FUNCTION networkle_require_mutable_bank(owner_id text, space_name text) RETURNS void AS $$
        BEGIN
            IF space_name IS NULL THEN RETURN; END IF;
            PERFORM pg_advisory_xact_lock_shared(hashtextextended(owner_id || ':' || space_name, 0));
            IF EXISTS (SELECT 1 FROM memory_policies WHERE company_id = owner_id
                       AND namespace = space_name AND read_only) THEN
                RAISE EXCEPTION 'memory_bank_read_only' USING ERRCODE = '23514';
            END IF;
        END
        $$ LANGUAGE plpgsql
    """)
    ctx.execute("""
        CREATE FUNCTION networkle_protect_memory_graph() RETURNS trigger AS $$
        DECLARE
            endpoint record;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                PERFORM networkle_require_mutable_bank(OLD.company_id, OLD.namespace);
            END IF;
            IF TG_OP <> 'DELETE' THEN
                PERFORM networkle_require_mutable_bank(NEW.company_id, NEW.namespace);
            END IF;
            IF TG_TABLE_NAME = 'relationships' THEN
                FOR endpoint IN SELECT DISTINCT company_id, namespace FROM networkle_entities
                    WHERE entity_id IN (OLD.source_entity_id, OLD.target_entity_id,
                                        NEW.source_entity_id, NEW.target_entity_id)
                LOOP
                    PERFORM networkle_require_mutable_bank(endpoint.company_id, endpoint.namespace);
                END LOOP;
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql
    """)
    for table in ("networkle_entities", "relationships"):
        ctx.execute(
            f"CREATE TRIGGER protect_memory_graph BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION networkle_protect_memory_graph()"
        )


def downgrade(ctx):
    for table in ("networkle_entities", "relationships"):
        ctx.execute(f"DROP TRIGGER protect_memory_graph ON {table}")
    ctx.execute("DROP FUNCTION networkle_protect_memory_graph()")
    ctx.execute("DROP FUNCTION networkle_require_mutable_bank(text, text)")
    ctx.drop_table("memory_policies")
    ctx.drop_table("memory_releases")
