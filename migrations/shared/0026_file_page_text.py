"""Снимок распознанного текста удаляется вместе с исходным документом."""

depends_on = "0025_document_revision"


def upgrade(ctx):
    ctx.create_table(
        "file_page_texts",
        fields=[
            {
                'name': 'file_page_text_id',
                'column_type': {
                    'kind': 'string',
                    'length': 64
                },
                'db_type': None,
                'nullable': False,
                'primary_key': True,
                'unique': False,
                'default': None,
                'auto_increment': False,
                'max_length': 64,
                'max_digits': None,
                'decimal_places': None
            },
            {
                'name': 'file_id',
                'column_type': {
                    'kind': 'string'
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
                'name': 'payload',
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
            }
        ],
        indexes=[
            {
                'name': 'file_page_texts_file_id_idx',
                'fields': [
                    'file_id'
                ],
                'unique': False,
                'method': None
            }
        ],
    )
    ctx.execute("""
        ALTER TABLE file_page_texts ADD CONSTRAINT file_page_texts_source_fk
        FOREIGN KEY (file_id) REFERENCES files(file_id) ON DELETE CASCADE
    """)


def downgrade(ctx):
    ctx.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM file_page_texts) THEN
                RAISE EXCEPTION 'Cannot discard recognized pages';
            END IF;
        END $$
    """)
    ctx.drop_table("file_page_texts")
