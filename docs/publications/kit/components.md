# Опись экземпляра для экспертизы

Экземпляр, который открывает эксперт, — https://linnex.io без ключа OpenRouter. Источник модели на этом экземпляре выбирается в каталоге платформы: свой OpenAI-совместимый адрес или локальный `provider_litserve`. OpenRouter — один из необязательных провайдеров (`core/ai/providers/specs.py`), в опись экземпляра не входит.

Сборка образа без GPU (`Dockerfile`, `Dockerfile.base`):

- базовый образ `ghcr.io/astral-sh/uv:bookworm-slim` (Debian bookworm);
- Python 3.14;
- UI-сборка `node:26-bookworm-slim`;
- PostgreSQL `pgvector/pgvector:0.8.7-pg18` (`deploy/postgres/Dockerfile`).

CentOS и RHEL в этих Dockerfile нет.

Отдельный GPU-образ `Dockerfile.base.gpu` ставит компоненты NVIDIA, включая `nvidia-curand`. Этот образ не является экземпляром для экспертизы: в выборке отказов Минцифры за 2026 год CUDA — частая причина отказа. Эксперту показывают контур без этого образа.

Хранение исходного текста и компиляция для заявления — ещё не в РФ. Канон сейчас — GitHub. Для пп. «и» п. 5 постановления № 1236 нужны приватный репозиторий и CI на инфраструктуре в РФ со справкой провайдера. Шаги — `docs/publications/gitverse/README.md`. GitHub после переноса остаётся публичным зеркалом.
