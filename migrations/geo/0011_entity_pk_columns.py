"""Суррогатный ключ каждой geo-таблицы называется по сущности."""

depends_on = "0010_gar_state_tables"

_COLUMNS = (
    ("geo_buildings", "geo_building_id"),
    ("geo_turn_restrictions", "geo_turn_restriction_id"),
    ("geo_traffic_signals", "geo_traffic_signal_id"),
    ("geo_road_vertices", "geo_road_vertex_id"),
    ("geo_road_edges", "geo_road_edge_id"),
    ("geo_barriers", "geo_barrier_id"),
    ("geo_addresses", "geo_address_id"),
    ("geo_regions", "geo_region_id"),
    ("geo_stats", "geo_stats_id"),
    ("geo_import_state", "geo_import_state_id"),
    ("geo_gar_addr_objects", "geo_gar_addr_object_id"),
    ("geo_gar_houses", "geo_gar_house_id"),
    ("geo_address_enrich", "geo_address_enrich_id"),
    ("geo_enrich_queue", "geo_enrich_item_id"),
    ("geo_source_cursors", "geo_source_cursor_id"),
    ("geo_sources", "geo_source_id"),
    ("geo_edge_overrides", "geo_edge_override_id"),
    ("geo_suppressions", "geo_suppression_id"),
    ("geo_address_overrides", "geo_address_override_id"),
)


def upgrade(ctx):
    """id → geo_<entity>_id."""
    for table, column in _COLUMNS:
        ctx.execute(f'ALTER TABLE {table} RENAME COLUMN id TO {column}')


def downgrade(ctx):
    """Вернуть колонку id."""
    for table, column in _COLUMNS:
        ctx.execute(f'ALTER TABLE {table} RENAME COLUMN {column} TO id')
