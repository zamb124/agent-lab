-- Создание БД сервисов и расширений pgvector.
-- Список имён БД дублирует migrations/services.json (postgres.databases / vector_extensions).
-- База platform_shared создаётся через POSTGRES_DB образа Postgres; здесь — остальные сервисные БД.

CREATE DATABASE platform_agents;
CREATE DATABASE platform_networkle;
CREATE DATABASE platform_sync;
CREATE DATABASE platform_rag;
CREATE DATABASE platform_worktracker;
CREATE DATABASE platform_office;
CREATE DATABASE platform_tracing;
CREATE DATABASE platform_search;
CREATE DATABASE platform_secrets;
CREATE DATABASE platform_wiki;
CREATE DATABASE platform_realtime;
CREATE DATABASE platform_stock;
CREATE DATABASE platform_shop;
CREATE DATABASE platform_geo;
CREATE DATABASE openfga;

GRANT ALL PRIVILEGES ON DATABASE platform_shared TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_agents TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_networkle TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_sync TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_rag TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_worktracker TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_office TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_tracing TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_search TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_secrets TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_wiki TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_realtime TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_stock TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_shop TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE platform_geo TO platform_user;
GRANT ALL PRIVILEGES ON DATABASE openfga TO platform_user;

\connect platform_shared
CREATE EXTENSION IF NOT EXISTS vector;

\connect platform_networkle
CREATE EXTENSION IF NOT EXISTS vector;

\connect platform_rag
CREATE EXTENSION IF NOT EXISTS vector;

\connect platform_geo
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgrouting;
