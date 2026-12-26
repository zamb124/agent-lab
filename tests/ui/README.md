# tests/ui — E2E UI и документация

Playwright E2E для SPA платформы. Сценарии с `@pytest.mark.scenario` генерируют пользовательские инструкции в `docs/scenarios/`.

## Запуск

```bash
make test ONLY=ui
make test ONLY=tests/ui/e2e/ WORKERS=1
make doc-screenshots
```

`WORKERS` по умолчанию учитывает CPU и RAM. Воркеры используют общий Chromium и отдельные компании. Каждый тест получает собственный контекст и очередь MockLLM.

Бюджет тела теста — **15 с** (`tests/ui/e2e/conftest.py`). Дольше только через `scenario(timeout_seconds=N)`.

### UI perf

На **каждый** прогон `tests/ui/e2e` collector автоматически пишет подробный отчёт — без флагов и без правок тел тестов.

Собирается:

- HTTP: method, path, status, duration_ms, resource_type, service prefix
- Navigation Timing (DCL / load)
- Long tasks (`PerformanceObserver`)

Артефакты:

```text
reports/tests/<id>/ui-perf/
├── SUMMARY.md                 # slowest tests, API paths, long tasks, errors
└── gw0/
    └── tests_ui_e2e_....json  # per-test отчёт
```

Метрики относительные (headless + xdist + MockLLM) — для поиска hotspots, не SLA. CI-gate по порогам в v1 нет.

### Параллель и изоляция

- **xdist:** `--dist=load` распределяет сценарии по мере освобождения воркеров. Для тестов и снимков портала действует один лимит `WORKERS`.
- **Company:** `ui_e2e_gw{N}` / subdomain `ui-gw{N}` — не shared `system` roster.
- **MockLLM:** scope `test_e2e_gw{N}`; браузер шлёт `X-Test-Scope` (см. `tests/ui/e2e_worker.py`).
- **Запрещено:** дописывать members в `system` из UI session fixtures; assert'ы на глобальный `system.members`.

## Новая инструкция

1. Зарегистрируйте **`tag`** в [`docs/scenarios/taxonomy.yaml`](../docs/scenarios/taxonomy.yaml) (если темы ещё нет).
2. Добавьте тест в `tests/ui/e2e/test_<service>_*.py`:

```python
@pytest.mark.scenario(
    service="sync",
    tag="chat",
    doc_slug="send-message-in-channel",
    title="Sync: отправка сообщения в канал",
    title_en="Sync: send a message in a channel",
    description=(
        "**Для чего:** …\n\n"
        "**Какие проблемы решает:** …\n\n"
        "**Результат:** …"
    ),
    description_en="…",
)
async def test_user_sends_message(scenario: ScenarioRecorder, sync_ui: AppUI, page: Page) -> None:
    await scenario.step(
        "Откройте канал",
        page,
        label_en="Open the channel",
        screenshot_name="channel-opened",
        details="Что сделать, зачем это нужно и что должно появиться на экране.",
        details_en="What to do, why it matters, and what should appear on screen.",
    )
    # Ещё 2–5 содержательных шагов.
    await scenario.step(
        "Проверьте отправленное сообщение",
        page,
        label_en="Verify the sent message",
        screenshot_name="message-visible",
        details="**Демонстрация результата.** …\n\n**Итог.** …",
        details_en="**Result demonstration.** …\n\n**Summary.** …",
    )
```

3. Делайте **4–7** пользовательских шагов. У каждого обязательны `page`, `details` и короткий смысловой `screenshot_name`.
4. `make doc-screenshots` — обновить README и статический сайт.

README и его PNG всегда лежат в одном каталоге:

```text
docs/scenarios/sync/chat/send-message-in-channel/
├── README.md
├── README.en.md
├── send-message-in-channel--01-channel-opened.png
└── send-message-in-channel--04-message-visible.png
```

Формат имени задаёт движок: `<doc_slug>--<номер>-<screenshot_name>.png`. Папка `screenshots/` запрещена.

## Маркетинговые кадры (`tests/ui/shots/`)

Высокоразрешённые (2x) скриншоты продуктов на реальных сидированных демо-данных —
для продуктовых страниц `/products/*` и секции «Возможности платформы» лендинга.

```bash
uv run pytest tests/ui/shots/test_marketing_shots.py -q          # весь suite (32 кадра)
uv run pytest tests/ui/shots/test_marketing_shots.py -k networkle -q   # подмножество
```

- Сценарий запрашивает данные нужного сервиса через сессионную фикстуру
  из `shots/conftest.py`, например `shot_office` или `shot_shops`. Каждый воркер
  готовит набор один раз в своей компании. У подготовки отдельный контекст
  запросов. Ошибка одного набора не блокирует кадры других сервисов.
- **Кадры:** `out/<name>.png` (gitignored). Каждый кадр обязателен к **ручному
  визуальному просмотру** — зелёный тест не означает красивый маркетинговый кадр.
- **Конвейер в лендинг:** `uv run python -m scripts.tools.land_optimize`
  (`sips -Z 2400` → `apps/frontend/ui/assets/images/land/optimized/`), затем
  экспорт URL в `apps/frontend/ui/_helpers/land-product-images.ts`.
- **Особенности:** cookie-баннер снимается до кадра (`dismiss_cookie_banner`);
  geo-кадры ждут реальный рендер карты (source features + `map.loaded()`);
  NetWorkle-граф кадрируется через `_fitNonce`, глубина — `_maxDepth` + `_rebuildGraphByMode()`.

### Кадры статей блога

Per-article shots: у статьи `blog/<slug>.md` свой модуль `tests/ui/shots/test_blog_<slug_underscores>_shots.py`,
фикстура `save_blog_shot(page, slug, frame)` пишет в `out/blog/<slug>/<frame>.png`.

```bash
uv run pytest tests/ui/shots/test_blog_agent_memory_shots.py -q   # кадры одной статьи
uv run python -m scripts.tools.blog_shots_optimize                   # все статьи: sips 1600 → assets
uv run python -m scripts.tools.blog_shots_optimize --slug ai-agent-memory
```

- **Конвейер в статью:** оптимизатор кладёт кадры в `apps/frontend/ui/assets/images/blog/<slug>/`;
  в markdown статьи `cover: <frame>.png` в YAML-шапке и inline `![alt](frame.png "подпись")` —
  сборка `scripts.seo.blog_build` сама переписывает src, проставляет размеры и оборачивает
  в `<figure>`. Ручные абсолютные src запрещены, существование файлов проверяет гейт `repo.blog_canon`.
- Кадр обязателен к визуальному просмотру как иллюстрация статьи: композиция, читаемость
  данных, отсутствие пустого viewport и незагруженных панелей.


## Office (`/documents`)

- Helpers: [`tests/ui/e2e/office_e2e_helpers.py`](e2e/office_e2e_helpers.py)
- Матрица покрытия: [`tests/ui/e2e/office_e2e_coverage_matrix.md`](e2e/office_e2e_coverage_matrix.md)
- Фикстура: `office_ui` (порт 9008, subdomain worker `ui-gwN`)
- API seed: `office_client_http`, `auth_headers_system` (токен worker-компании); для RAG — `rag_service`, `rag_worker`
- Анонимный preview: `ui_page_anonymous`

## Правила

| Поле | Правило |
|---|---|
| `service` | Ключ из taxonomy: `sync`, `flows`, `platform`, `networkle`, `rag`, `frontend`, `office` |
| `tag` | Обязан существовать в `taxonomy.yaml` для этого `service` |
| `doc_slug` | kebab-case, уникален внутри `service` |
| URL в доке | `/documentation/scenarios/{service}/{doc_slug}/` |

Подробнее: [`doc-sources.md`](../doc-sources.md), [`.cursor/rules/testing.mdc`](../.cursor/rules/testing.mdc).
