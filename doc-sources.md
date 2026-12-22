# Исходники пользовательской документации

Сборка: **`make doc`** — `scripts/gates/repo/scenario_docs_quality.py` → `scripts/docs/prepare.py` (деревья **`build/documentation-ru/`** и **`build/documentation-en/`**) → два прохода **`uv run --group docs zensical build`**. Артефакт: **`documentation-dist/`** (RU) и **`documentation-dist/en/`** (EN), раздача **`/documentation/`** и **`/documentation/en/`**.

Сборщик [scripts/docs/prepare.py](scripts/docs/prepare.py) копирует [логотипы сервисов](core/frontend/static/assets/service_logos/) прямо в каталог `assets/` каждой языковой сборки. Для логотипа и значка сайта он использует `frontend_logo.svg`.

**Ask AI:** грузит `/static/core/lib/embed-flow-ui/flow-ui-embed-autoload.js` и session API `/frontend/api/public/docs-assistant/session`. Работает только там, где есть mount платформы (`/documentation/` на frontend или `make doc-serve` → `scripts/docs/dev_server.py`). Голый `zensical serve` (`make doc-serve-zensical`) отдаёт HTML на `/static/core/*` → MIME error у module script.

## Разделы сайта

| Раздел | Источник |
|---|---|
| Home | `docs/index.md`, `docs/en/index.md` |
| **Маршруты обучения** | генерируется из `docs/scenarios/taxonomy.yaml` → `start-here.md` |
| Первый запрос к API | `docs/quickstart.md`, `docs/en/quickstart.md` |
| API | OpenAPI → `scripts/docs/openapi_to_markdown.py` |
| Инструкции | `docs/scenarios/` + hub-страницы из taxonomy; **sidebar** — основной путь навигации |

## Навигация инструкций

- `scripts/docs/prepare.py` собирает меню `project.nav` в `build-zensical.<locale>.toml`, каталог сервисов на главной и разделы инструкций из одного реестра. Для UI Kit выделена самостоятельная ветка. Страницы в дереве сборки остаются плоскими `scenarios/<service>/<slug>.md`.
- Новая инструкция в существующем сервисе и теге попадает в раздел автоматически. Заголовок и краткое описание берутся из README, созданного UI-тестом. Уроки из `learning_paths` внутри темы идут в порядке обучения, затем остальные инструкции. Для прямой публикации в каталоге добавление в учебный маршрут не требуется.
- Новый тег регистрируется в `services.<service>.tags` с подписями для двух языков и порядком. Новый сервис также включается в `service_order`. Поле `featured_slug` выбирает вводную статью сервиса. Ссылки `learning_paths[].steps[].href` описывают только отобранные учебные маршруты и переходы между уроками.
- Zensical: `navigation.indexes` — кликабельный заголовок секции на hub; **без** `navigation.expand` (секции свёрнуты, кроме активной ветки).

## Локали документации

- RU: `/documentation/`; EN: `/documentation/en/`.
- Ссылки из SPA: `core/frontend/static/lib/utils/documentation-url.js` — locale-aware (`state.i18n.locale`).
- `platform-help-hint` с `docHref` автоматически подставляет `/documentation/en/` при locale `en`.

## Сценарии E2E → docs/scenarios

- Тесты пишут **`README.md`**, **`README.en.md`** и PNG рядом с ними ([`tests/ui/scenario_doc.py`](tests/ui/scenario_doc.py)).
- Путь в репозитории: **`docs/scenarios/<service>/<tag>/<slug>/`**.
- Имя PNG: **`<slug>--<номер>-<понятное-имя>.png`**. Смысловая часть задаётся через `scenario.step(..., screenshot_name="...")`; каталог `screenshots/` запрещён.
- Тег **`tag`** — группировка на hub-странице сервиса; в URL **нет** уровня tag: **`/documentation/scenarios/<service>/<slug>/`**.
- Для новой инструкции укажите стабильный `doc_slug` в маркере. Он уникален внутри `service` и сохраняется при смене темы или названия.
- **`tag`** должен быть в [`docs/scenarios/taxonomy.yaml`](docs/scenarios/taxonomy.yaml) — иначе CI падает.

Для обновления всех иллюстраций запустите **`make doc-screenshots`**. Команда поднимает тестовый стек, запускает сценарии Desktop, веб-приложений и UI Kit, затем собирает портал с проверкой обеих локалей и SEO. Для Desktop нужен Rust. Как и `make test-up`, команда сбрасывает тестовую БД.

Каждая инструкция записывается во временный каталог. После успешного теста и завершения его фикстур [обработчик публикации](tests/ui/doc_publication.py) переносит оба README и PNG в каталог инструкции. При падении сохраняется предыдущая версия. **`make doc`** пересобирает сайт из имеющихся материалов без запуска браузера.

## SEO-артефакты документации

`scripts/docs/seo_postbuild.py` запускается после `postprocess` в `make doc` и Dockerfile. Для каждой страницы он формирует зеркало `index.md`, ссылки на обе локали, TechArticle и BreadcrumbList. Для инструкции исходником даты служит README нужного языка в каталоге тега. Поисковый индекс Zensical и файлы `llms.txt` и `llms-full.txt` пересобираются вместе с порталом.

При сборке проверяются canonical, совпадение набора страниц в RU и EN, полнота обеих карт сайта и наличие каждой инструкции в меню, поиске и `llms.txt`. Команда `uv run python -m scripts.seo.index_now --dry-run` проверяет сбор URL без отправки. Публикацию в поисковой выдаче определяют сами поисковые системы.

## Блог

Источник — `blog/<slug>.md` + `blog/<slug>.en.md` (YAML-шапка: `title`, `summary`, `date`, `updated`, `author`, `tags`, `draft`). Сборка — `python -m scripts.seo.blog_build` (часть `make ui-build`/`seo-build`) → `seo-dist/`: статические страницы постов с BlogPosting JSON-LD и hreflang, `body.html` для `/api/public/blog/post`, `index.json` (каталог + sitemap-blog), `feed.xml`. Правила канона — `.cursor/rules/seo.mdc`.

### Качество скриншотов (норма)

- Браузерный контекст e2e: **viewport 1440×900, `device_scale_factor=2`** → desktop PNG **2880×1800**
  (`tests/ui/conftest.py::_new_browser_context`, тот же кадр, что у marketing shots).
- Мобильный сценарий задаёт `set_viewport_size` явно (390×844 → PNG ~780×1688).
- Gate предупреждает о PNG с «@1x-подобной» шириной (901–2499px) — признак устаревшего или неверного контекста.
- Видимый контент — реалистичные демо-данные (названия, имена, фото), а не сырые `unique_id` на кадрах.
- Каждая новая инструкция проходит self-review на портале: страница открывается, все PNG осмотрены глазами,
  инструкция находится из sidebar-меню и поиском портала, карточка видна на hub сервиса.

## Стиль инструкции (канон)

- Заголовок шага: **`## Шаг N. …`** (EN: **`## Step N. …`**).
- Авторский стандарт — **4–7 шагов** на инструкцию; технический gate дополнительно проверяет наличие PNG, плоское размещение и формат имени.
- Перед скриншотом: зачем этот шаг и что видно на экране (см. `sync-complete-guide`).
- У каждого шага обязательны понятный `details` и короткий `screenshot_name`, описывающий состояние на снимке.
- Без непонятного жаргона.
- **EN обязателен:** у `@pytest.mark.scenario` — `title_en` и `description_en`; у каждого `scenario.step` — `label_en`; если есть `details=` — также `details_en`.
- После правок EN-метаданных без E2E: `uv run python -m scripts.docs.regenerate_scenario_readme_en`.

## Taxonomy

[`docs/scenarios/taxonomy.yaml`](docs/scenarios/taxonomy.yaml) — порядок сервисов, подписи тегов, `featured_slug`, learning paths для «Маршруты обучения».

Новый сценарий:

1. Добавить `tag` в taxonomy (если новая тема).
2. E2E с `@pytest.mark.scenario(service=..., tag=..., doc_slug=...)`.
3. `make doc-screenshots`.
