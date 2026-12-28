# Размещение Linnex MCP

28 декабря 2026 года, UTC · [Все заявки](../README.md) · [Материалы](../kit/mcp.md) · [Условия каталогов](../../research/linnex-agent-access/mcp-runet.md)

**26 адресатов и один выпуск для Docker.** На 12 площадках заполнено 13 форм, включая отдельные заявки на сервер и навыки в NeuralDeep. В GitVerse и GitHub открыты четыре PR и два обращения. Ещё восьми командам отправили письма. Два письма касаются обновления существующих записей. Включение в сторонний каталог проверяем отдельно по открытой карточке. Публичный контакт — info@linnex.io.

## Что проверено на стороне Linnex

- Единая запись [io.linnex/linnex 1.0.3](https://registry.modelcontextprotocol.io/v0.1/servers/io.linnex%2Flinnex/versions/1.0.3) указывает на `https://linnex.io/mcp`. У [плагинов v1.0.6](https://github.com/zamb124/linnex-plugins/releases/tag/v1.0.6) свой цикл версий. В пакете 28 навыков. Открытые ранее карточки [Glama](https://glama.ai/mcp/connectors/io.linnex/linnex) и [NexIP](https://nexip.ru/mcp-servers/linnex-9e6c6e317e3f) в число заявок не входят.
- В 04:39, 06:21 и 07:59 UTC проверены основной домен и действующий поддомен компании. Оба показали 33 инструмента и 20 заданий. POST с `initialize`, `tools/list` и `prompts/list` вернул 200. Попытки `tools/call` и `prompts/get` без входа вернули 401. Сверка публикации, OAuth и каталога через `make agent-stores-verify` прошла. В последнем замере выполнено по 16 запросов. Схемы обоих профилей совпали с эталоном `d8bdf392`. Поддомены отдельных компаний в каталоги не подаём.
- В клиенте проверяем [подключение](https://linnex.io/documentation/mcp/) и [сравнение договора с памятью](https://linnex.io/documentation/mcp-prompts/#contract_compare) раздельно. Для второго шага нужны OAuth, разрешённая тестовая коллекция и банк памяти. Из факта обнаружения инструментов нельзя заключить, что клиент успешно выполнил чтение.

## Подтверждения форм

| Площадка | Что произошло 28 декабря | Что проверить после решения |
|---|---|---|
| [TopMCP](https://topmcp.ru/add-mcp/) | Сайт подтвердил передачу на модерацию. Указаны основной адрес, пример Claude Code и иконка | Поиск по бренду, поле Endpoint, рабочая команда подключения. Один из источников [исследования](https://habr.com/ru/articles/1125534/) |
| [RusMcp №362](https://rus-mcp.ru/account.html#s/362) | Профиль Linnex подтверждён. При подаче 516 мс, при повторной проверке 322 мс. В деталях заявки 33 инструмента, у каждого есть описание и входная схема. Включена публикация после одобрения | Перепроверить список и карточку. В сводке до модерации отображалось 0. Каталог помечает вариант с обязательным аккаунтом как платный. В описании уточнены условия базового доступа |
| [mcpcli](https://mcpcli.ru/submit) | Заявка сохранена для сверки с документацией поставщика | Сопоставить конфигурацию с Registry. Отдельно проверить возможность публикации связки RAG и Memory |
| [SkillFoxx](https://skillfoxx.ru/submit) | Автоматическая проверка server.json без ошибок, заявка у редактора. Принято [согласие на обработку данных заявки](https://skillfoxx.ru/consent) для ответа на публичный адрес | Проверить обе языковые версии и ссылку на установку |
| [Connectors.fun](https://connectors.fun/ru/submit) | Сервер принят на проверку. Указаны OAuth, русский язык и необходимость подтверждения изменений | Проверить русскую выдачу и фильтр региона |
| [MCPHive](https://mcphive.ru/submit) | Сайт принял заявку на модерацию | Сопоставить поиск на сайте и [выдачу для агентов](https://mcphive.ru/ai) |
| [ProMCP](https://pro-mcp.ru/submit) | Форма сохранила предложение сервера | Найти по домену и проверить источник |
| [Каталог MCP](https://mcp-katalog.ru/suggest) | Форма подтвердила отправку. Указан открытый репозиторий установки | Проверить, что карточка ведёт на удалённый сервис |
| [MCPishka](https://mcpishka.ru/submit) | На модерации пример проверки срока доставки в своём договоре. Описаны `rag_search` и `networkle_memory_recall` с параметрами по схемам сервера | В категории услуг сверить назначение обоих инструментов, OAuth и источники |
| [MCP Servers](https://mcpservers.org/submit) | Бесплатная заявка в Memory принята. Заявленный срок проверки до двух недель | К 11 января проверить наличие и ссылку подключения |
| [PulseMCP](https://www.pulsemcp.com/submit) | Получен [AI Catalog](https://linnex.io/.well-known/ai-catalog.json) с одним сервером. Последний подтверждённый этап — обработка | Сверить импорт с Registry, исключить дубли старого адреса |

## GitHub

Все пять обращений открыты. В [PR №1143](https://github.com/sylviangth/awesome-remote-mcp-servers/pull/1143) GitHub показывает `UNSTABLE`, хотя конфликтов нет и результаты проверок не опубликованы. В подборках нужно дождаться слияния и появления записи в основной ветке.

| Обращение | Предмет и проверка |
|---|---|
| [HubMCP №2](https://github.com/hubmcp/awesome-russian-mcp/issues/2) | В форме нет сервиса Linnex. Запрошено сопоставление с записью Registry. После ответа проверить автоимпорт в подборку и на сайт до повторной подачи |
| [Skilldeck №6](https://github.com/tonyprots/skilldeck-registry/issues/6) | Передача проекта между сессиями. Проверить установку навыка `linnex-project-handoff` из опубликованного каталога |
| [awesome-ru-ai-skills №7](https://github.com/smvlx/awesome-ru-ai-skills/pull/7) | Сравнение договора с памятью. Редактору указано, что версия зафиксирована тегом и манифестом. Ссылка ведёт на `linnex-contract-compare` |
| [sylviangth №1143](https://github.com/sylviangth/awesome-remote-mcp-servers/pull/1143) | Раздел Knowledge & Memory. Сверить URL и описание доступа к источникам |
| [jaw9c №5239](https://github.com/jaw9c/awesome-remote-mcp-servers/pull/5239) | Адрес сервера и подключение Claude. В PR указаны результаты проверки и ограничение по интерактивному входу Claude.ai |

## Письма

Отправка из почты подтверждена. Получение, начало пилота и решение о размещении требуют ответа адресата.

| Адресат | Цель и результат |
|---|---|
| [AgentBouncer](https://agentbouncer.io/ru/contact) | На hello@agentbouncer.io отправлен адрес для следующего замера авторов [статьи на Хабре](https://habr.com/ru/articles/1125534/). Попадание в выборку зависит от исследователей |
| [MCP Protocol](https://mcpprotocol.ru/katalog/metodika/) и [Агентономика](https://agentonomika.ru/guides/mcp/katalog/) | Сервер получателя отклонил первое письмо на info@mcpprotocol.ru с ошибкой 550. Повторно направлено редакции на info@agentonomika.ru. Одна заявка, доставка по второму адресу пока не подтверждена |
| [Руки](https://ruki.one/catalog) | На support@ruki.one отправлена заявка разработчика в закрытую бету |
| [Блоха](https://bloha.ai/mcp/publish) | На support@bloha.ai предложено проверить интеграцию и OAuth на синтетических данных. Пилот ещё не проведён |
| [Edge AgentHub](https://landing.edgefocus.ru/ru/agenthub-partners/7/) | Через [контакт технологических партнёров](https://edgeivaikin.com/ru/partners/) hello@edgeivaikin.com запрошена проверка совместимости с RAG и памятью. Платные работы не заказаны |
| [APIs.io](https://apis.io/providers/linnex-io/) | На info@apis.io передана правка адреса существующей записи. Проверить [профиль](https://artifacts.apis.io/linnex-io/apis.yml) после обновления |
| [Toolpulse](https://toolpulse.avanciq.com/s/io-linnex-linnex-9e6c6e/) | На hello@avanciq.com запрошена повторная проверка текущего адреса. В карточке остался замер от 21 декабря с ответом 401 и без списка инструментов |
| [MCP Каталог](https://mcp-catalog.ru/feedback) | Приём через форму недоступен. На опубликованный адрес support@mcp-catalog.ru отправлено одно предложение добавить Linnex. В том же письме запрошено рассмотрение для allmcp.ru при общей редакции. Gmail подтвердил отправку. Ответа пока нет |

## GitVerse, NeuralDeep и Docker

| Площадка | Результат | Как проверить |
|---|---|---|
| [GitVerse Marketplace №36](https://gitverse.ru/marketplace/mcp/pulls/36) | Открыт PR из [ветки с тремя файлами](https://gitverse.ru/zambas/mcp/content/linnex-remote-mcp) в `marketplace/mcp:master`. Коммит `dd42a3b`. [Оба манифеста и иконка](../../research/linnex-agent-access/mcp-runet.md#gitverse--конкретный-состав-pr) совпадают с выпуском 1.0.6. Запрошено ревью владельцев кода | Дождаться слияния. Найти Linnex в [маркетплейсе](https://gitverse.ru/services/marketplace/mcp), проверить категорию и инструкции RU и EN |
| [NeuralDeep](https://neuraldeep.ru/submit) | Площадка дважды подтвердила приём на модерацию. Сервер Linnex подан в «Российские», [пакет из 28 навыков](https://github.com/zamb124/linnex-plugins/tree/v1.0.6/plugins/portable/skills) в «утилиты». Анализатор площадки принял `marketplace.json` по пяти проверкам без замечаний | В [каталоге](https://neuraldeep.ru/skills) найти обе записи без входа. Сверить адрес сервера и установку `linnex-project-handoff` и `linnex-contract-compare` |
| [Linnex для Docker MCP Toolkit](https://github.com/zamb124/linnex-plugins/releases/tag/docker-mcp-v1.0.3) | Опубликованы каталог, профиль и SHA256SUMS. Выпуск привязан к коммиту `40b5441`, основная версия плагинов осталась v1.0.6. После скачивания без авторизации контрольные суммы совпали. В чистых профилях Docker MCP Gateway 0.38.0 и 0.44.3 обнаружили по 33 инструмента и 20 шаблонов в режиме `--dry-run` | [Каталог](https://github.com/zamb124/linnex-plugins/releases/download/docker-mcp-v1.0.3/linnex-catalog.yaml) проверен на 0.38.0, [профиль](https://github.com/zamb124/linnex-plugins/releases/download/docker-mcp-v1.0.3/linnex-profile.yaml) на 0.44.3. Вход и первое чтение через Docker требуют отдельной проверки |

Самостоятельный выпуск Linnex устанавливается по [инструкции](https://github.com/zamb124/linnex-plugins/releases/tag/docker-mcp-v1.0.3). [Официальный репозиторий Docker](https://github.com/docker/mcp-registry) архивирован, GitHub отказал в создании PR с HTTP 403. [Проверенная конфигурация для подачи](https://github.com/zamb124/mcp-registry-docker/tree/linnex-remote-mcp/servers/linnex) сохранена на случай возобновления приёма. Появление в каталоге Docker Hub не подтверждено.

## Что осталось

| Площадка | Что блокирует прямую отправку |
|---|---|
| [allmcp.ru](https://allmcp.ru/submit/) | Веб-форма отключена. Telegram не соединился с [ботом ATOMNO](https://t.me/atomno_support_bot). Просьба в письме MCP Каталогу не подтверждает приём заявки allmcp.ru. Проверить ответ перед обращением в Telegram |
| [Promptslib](https://promptslib.org/ru/mcp/submit) | Для подачи нужны вход, ссылка и описание. Страница не открылась в двух браузерах. Аккаунт не создавали. Прямая заявка не отправлена |

## Контроль публикации

1. **29 декабря.** Сверить решения редакций, статус PR в GitVerse и GitHub, обе заявки NeuralDeep, ответ MCP Каталога, счётчик RusMcp и импорт PulseMCP. Запись после модерации искать по имени и адресу. Повторную заявку без проверки дублей не отправлять.
2. **4 января.** Для каждой новой карточки записать открытый URL, дату, категорию и результат поиска по запросам «Linnex», «MCP поиск по документам», «память ИИ-агента». Отдельно отметить видимость в Яндексе и наличие рабочего подключения.
3. **11 января.** Проверить оставшиеся решения и корректность адреса в APIs.io. Для опубликованных карточек пройти [проверку клиента](../../research/linnex-agent-access/mcp-acceptance.md) и сохранить результат первого чтения с тестовыми данными. Успешный ответ на служебный запрос и наличие карточки проверяются раздельно.
