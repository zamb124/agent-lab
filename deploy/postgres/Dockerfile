# Образ Postgres платформы: pgvector + PostGIS + pgRouting.
# База — зеркало Docker Hub, пакеты — зеркало PGDG на Яндексе, та же major-версия PG.
FROM dh-mirror.gitverse.ru/pgvector/pgvector:0.8.7-pg18

COPY deploy/scripts/apt_rf_mirrors.sh /tmp/apt_rf_mirrors.sh
RUN bash /tmp/apt_rf_mirrors.sh \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-18-postgis-3 \
        postgresql-18-postgis-3-scripts \
        postgresql-18-pgrouting \
        postgresql-18-pgrouting-scripts \
    && rm -rf /var/lib/apt/lists/* /tmp/apt_rf_mirrors.sh
