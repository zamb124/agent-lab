"""Convert only the exact, known output error messages. Preserve the original language for rollback."""

depends_on = "0013_attachment_import"


def upgrade(ctx):
    ctx.execute("""
        UPDATE networkle_entities
        SET attributes = jsonb_set(attributes, '{ai_analysis_last_error}',
            jsonb_build_object('code', 'output_limit', 'language',
                CASE WHEN attributes ->> 'ai_analysis_last_error' = 'Ответ превысил лимит модели. Увеличьте лимит ответа или выберите меньше типов для извлечения.' THEN 'ru' ELSE 'en' END))
        WHERE entity_type = 'note' AND attributes ->> 'ai_analysis_last_error' IN ('Ответ превысил лимит модели. Увеличьте лимит ответа или выберите меньше типов для извлечения.', 'The model reached its output limit. Increase the output limit or request fewer types.')
    """)


def downgrade(ctx):
    ctx.execute("""
        UPDATE networkle_entities
        SET attributes = jsonb_set(attributes, '{ai_analysis_last_error}',
            to_jsonb((CASE WHEN attributes #>> '{ai_analysis_last_error,language}' = 'ru'
                THEN 'Ответ превысил лимит модели. Увеличьте лимит ответа или выберите меньше типов для извлечения.' ELSE 'The model reached its output limit. Increase the output limit or request fewer types.' END)::text))
        WHERE entity_type = 'note' AND attributes -> 'ai_analysis_last_error' IN (
            '{"code":"output_limit","language":"ru"}'::jsonb,
            '{"code":"output_limit","language":"en"}'::jsonb
        )
    """)
