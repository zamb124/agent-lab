# Инструменты

Матрица инструментов скила. Инструмент без строки здесь не используется; новый инструмент получает строку в том же изменении, что и код.

## Есть

| Инструмент | Команда или вход | Шаг цикла |
|---|---|---|
| Веб-поиск и чтение страниц | WebSearch, WebFetch (Cursor) | статус, `refresh`, мониторинг, подборки |
| Индекс рунета Linnex | `platform search "<запрос>" --provider runet --limit 20`; провайдеры — `platform search-providers` (`search.mdc`) | мониторинг, поиск подборок и упоминаний |
| Браузер | MCP `cursor-ide-browser` ([browser.md](browser.md)) | публикация, NetWorkle, Worktracker, протокол AI-видимости |
| Документы | `platform docs-catalogs`, `platform docs-ls`, `platform docs-add`, `platform files-get`, `platform files-download` (`sdk.mdc`) | черновики, реестр аккаунтов, журналы |
| Блог linnex.io | `blog/<slug>.md` и `blog/<slug>.en.md`, сборка `python -m scripts.seo.blog_build`, RSS `feed.xml`, IndexNow — CronJob `seo-indexnow` (`seo.mdc` § Инварианты) | свой канал, импорт RSS в Дзен |
| Визиты | событие `seo.visit` в Loki (`log_type=seo`, поля `utm_*`, дашборд `21-seo-visibility`); доступ — скил `devops-engineer` | статус, замер |
| Счётчики | Яндекс Метрика `115021887` и Google tag `GTM-N72T6VSR` на linnex.io (инжект после согласия на аналитику, `seo.mdc` § Инварианты); цели `lead_submit`/`demo_start`, Вебвизор и карты в UI Метрики | замер, конверсии |
| Атрибуция заявок | поля `utm_*`/`referer_host`/`landing_path` в `lead_requests`; просмотр — страница заявок консоли system, лог `seo.lead_saved` в Loki (дашборд `21-seo-visibility` § Источники и конверсии) | замер, атрибуция |
| Решения владельца | AskQuestion | bootstrap, решение |
| План | `CreatePlan` в режиме планирования Cursor | `plan` |

## Нет

1. **Монитор упоминаний.** Скрипт в `scripts/tools/` над Yandex Search API (отложенный режим — 30,5 ₽ за 1 000 запросов, днём — 488 ₽), TGStat API (`posts/search`, от 2 100 ₽ в месяц), Telemetr API (от 1 900 ₽ в месяц, Telegram и MAX), Osnova API vc.ru и RSS поиска Хабра; результат — строки журнала `mentions.md` с разметкой тона.
2. **Проба AI-видимости через API.** Yandex Search API, метод `gen/search` (ответ и источники, около 5 080 ₽ за 1 000 запросов; совпадение с ответами Алисы в выдаче не подтверждено); DeepSeek API с `deepseek_web_search`. GigaChat API без поиска показывает только память модели о бренде. Прогон протокола [geo.md](geo.md) § Протокол AI-видимости через Search API — около 1 200 ₽ в месяц.
3. **Команды `platform` для NetWorkle и Worktracker.** Создание и правка `content`, `campaign`, `organization`, заметок, задач и карточек по REST-зеркалу `op_*` вместо работы в консоли через браузер. Строит `backend-engineer`, норма — `sdk.mdc`.
4. **Стадии `content` на доске.** `_STATUS_STATE_MAP` (`apps/crm/services/crm_work_item_service.py`) не знает `idea`, `drafting`, `in_review`, `approved`, `published`, `archived`: парная карточка остаётся `open`. Строит `backend-engineer`, норма — `crm.mdc`.
5. **Загрузка картинок в редакторы площадок.** В `cursor-ide-browser` закрыт file-input; картинки вставляются только по URL.
6. **Платный мониторинг соцмедиа.** Brand Analytics — от 35 000 ₽ в месяц (Statistics API — с тарифа 77 000 ₽, https://brandanalytics.ru/en-RU/price/), Медиалогия — от 22 000 ₽ в месяц (https://www.mlg.ru/products/smm/), Крибрум — по запросу. Только по решению о бюджете. IQBuzz не открывается, YouScan ушёл из РФ.
7. **Цель signup в консольной зоне и сквозная аналитика.** Цели `lead_submit`/`demo_start` замеряют лендинг, но регистрация компании после заявки целью не стала — воронка до оплаты не сходится. Сквозная аналитика (Roistat — от 6 500 ₽ в месяц, Callibri — от ~1 140 ₽ в месяц за инструмент, ориентиры декабрь 2026) отложена до решения о бюджете.

## Перенос в Flows

- Импорт — Skill Library (`/flows/skills`), фабрика `flows/agent_skill_import` (`agent_skills.mdc`). Парсер `parse_skill_md` (`apps/flows/src/models/agent_skill.py`) читает `name`, `description`, `depends_on` и `allowed-tools`; `name` — slug до 64 символов, равный имени каталога, `description` — до 1024 символов.
- `allowed-tools` и `depends_on` проверяются при сохранении: каждый tool — builtin или из каталога компании, каждый skill из `depends_on` уже существует. В этом `SKILL.md` их нет: Cursor их не использует.
- References импорт не читает. Файлы `references/*.md` загружает только seed: `PLATFORM_ASSISTANT_SEED_SKILL_IDS` (`apps/flows/src/services/platform_assistant_skills.py`), каталог `apps/flows/bundles/_seed/agent_skills/`. Скил попадает в seed отдельным изменением с правкой `agent_skills.mdc`.
- Tools Flows для этого скила: `web_search`, `runet_search`, `index_search` (`apps/flows/tools/web/index_search.py`), `browser_page_markdown`, `browser_page_snapshot`, `browser_duckduckgo_links` (`apps/flows/tools/web/web_browser.py`); набором они подключаются через `depends_on: web-research`.
- Публикации в Flows нет: у `llm_node` нет браузерных действий и CLI. В Flows скил работает в режимах `audit` и `plan` и в `piece` до черновика.
