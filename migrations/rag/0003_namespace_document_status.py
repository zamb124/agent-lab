"""Одна текущая попытка индексации на пару пространства и файла."""

depends_on = "0002_vector_document_id"


def upgrade(ctx):
    """Сохранить попытки и их task_id, убрать привязку к физическому хранилищу."""
    ctx.execute("""
        ALTER TABLE document_processing_status
            ADD COLUMN document_processing_status_id VARCHAR(32) NOT NULL
                DEFAULT replace(gen_random_uuid()::text, '-', ''),
            DROP CONSTRAINT document_processing_status_pkey,
            ADD PRIMARY KEY (document_processing_status_id),
            ADD CONSTRAINT document_processing_status_namespace_document_key UNIQUE (namespace_id, document_id),
            DROP COLUMN s3_key,
            DROP COLUMN s3_bucket
    """)
    ctx.execute("ALTER TABLE document_processing_status ALTER COLUMN document_processing_status_id DROP DEFAULT")


def downgrade(ctx):
    """При нескольких индексах одного файла PostgreSQL отклонит весь ALTER без потери строк."""
    ctx.execute("""
        ALTER TABLE document_processing_status
            DROP CONSTRAINT document_processing_status_pkey,
            DROP CONSTRAINT document_processing_status_namespace_document_key,
            ADD PRIMARY KEY (document_id),
            DROP COLUMN document_processing_status_id,
            ADD COLUMN s3_key VARCHAR(1000),
            ADD COLUMN s3_bucket VARCHAR(255)
    """)
