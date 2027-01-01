# Размещение Linnex MCP

Сверка 31 декабря 2026 года, UTC · [Новые каналы РФ](../market-ru.md) · [Все заявки](../README.md) · [Материалы](../kit/mcp.md) · [Условия каталогов](../../research/linnex-agent-access/mcp-runet.md)

**Где уже можно найти Linnex.** [Сервер](https://linnex.io/mcp) · [Инструкция](https://linnex.io/documentation/mcp/) · [Карточки и версии](#опубликовано) · [Заявки](#подтверждения-форм) · [GitHub](#github) · [Письма](#письма) · [GitVerse и NeuralDeep](#gitverse-neuraldeep-и-docker) · [Поиск и установка](#поиск-и-установка) · [Кандидаты](#кандидаты) · [Следующие проверки](#контроль-публикации)

## Опубликовано

31 декабря проверены страницы из таблицы, GitHub Releases и официальный Registry. Установки и тесты с авторизацией учитываем по дате последнего прогона. В таблице разделены официальные выпуски, карточки и отчёты сторонних сервисов. Один сервер `io.linnex/linnex` может встречаться в нескольких каталогах. Поддомены компаний в них отдельно не подаём.

| Где найти | Что доступно без входа | Что ещё проверить |
|---|---|---|
| [MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.linnex%2Flinnex/versions/latest) | 1.0.3, `active`, `isLatest=true`, Streamable HTTP, `https://linnex.io/mcp` | Сверять адрес в копиях реестра |
| [GitHub Plugins v1.0.6](https://github.com/zamb124/linnex-plugins/releases/tag/v1.0.6) | Тег и main на `40b5441`, [28 навыков](https://github.com/zamb124/linnex-plugins/tree/v1.0.6/plugins/portable/skills). [Проверены установки](../../research/linnex-agent-access/mcp-acceptance.md#навыки-106) в Codex, Claude Code, Copilot, Antigravity и Gemini CLI | Вход и первое чтение в каждом клиенте. Отдельно [решение Awesome Copilot](../awesome-copilot/README.md) |
| [Docker MCP Toolkit](https://github.com/zamb124/linnex-plugins/releases/tag/docker-mcp-v1.0.3) | Собственный выпуск 1.0.3, три файла. [Результаты проверки и ограничение Docker Hub](#gitverse-neuraldeep-и-docker) | Проверить чтение через OAuth |
| [Агентономика](https://agentonomika.ru/guides/mcp/katalog/linnex/) | Карточка в «Облако и бизнес-сервисы» и [servers.json](https://agentonomika.ru/guides/mcp/data/servers.json). Статус active, официальный сервер, верный remote_url, в инструкции есть поддомен компании | В JSON поле url ведёт на прежний домен mcpprotocol.ru, repo_url пуст. Предложить редакции актуальную ссылку и репозиторий установки |
| [allmcp.ru](https://allmcp.ru/servers/linnex-mcp/) | «Продуктивность и заметки», 33 инструмента, 20 шаблонов, адрес /mcp. Есть в [карте сайта](https://allmcp.ru/sitemap.xml) | Повторная подача через Telegram больше не нужна |
| [MCP Каталог](https://mcp-catalog.ru/servers/linnex-mcp) | В [индексе из 3 184 записей](https://mcp-catalog.ru/api/search-index.json) найден `linnex-mcp`. Карточка показывает OAuth, /mcp и 33 инструмента | Отметка площадки «Не проверено». Это опубликованная карточка без подтверждения работоспособности каталогом |
| [HubMCP](https://hubmcp.ru/mcp/linnex/) | 31 декабря проверены [официальный сервер](https://hubmcp.ru/server/zamb124__linnex-plugins/), 33 инструмента, `https://linnex.io/mcp`, [список официальных серверов](https://hubmcp.ru/official/) и [подборка на GitHub](https://github.com/hubmcp/awesome-russian-mcp#linnex) | [Обращение закрыто](#github). При обновлении сервера сверить число инструментов в карточке |
| [MCP Servers](https://mcpservers.org/servers/linnex-io-documentation-en-mcp) | 29 декабря пришло одобрение. 31 декабря в браузере открылась карточка в Memory. В ней есть основной адрес, поддомен компании, OAuth, `rag_search` и `networkle_memory_recall` | Проверить первое чтение в клиенте. Автоматический запрос к странице получил 403 от защиты сайта |
| [NexIP](https://nexip.ru/mcp-servers/linnex-9e6c6e317e3f) | 1.0.3, /mcp, данные разработчика | Независимых проверок на странице нет |
| [Glama](https://glama.ai/mcp/connectors/io.linnex/linnex) | 31 декабря по тесту в 16:53 статус Healthy. Доступность за 24 часа по данным площадки выросла с 60% на 28 декабря до 100% на 31 декабря. Оценка описаний TDQS B, 3,3 из 5 по 33 инструментам | Перепроверить стабильность и различимость поиска по документам, RAG и памяти. Показатель Glama относится только к её наблюдениям |
| [AI Models Info](https://ai.tn/mcp/io-linnex--linnex) | 31 декабря в команде, JSON и тексте есть /mcp. Старый адрес от 28 декабря в HTML больше не найден | При следующем выпуске проверить импорт |
| [Toolpulse](https://toolpulse.avanciq.com/s/io-linnex-linnex-9e6c6e/) | Версия 1.0.3. Вверху страницы и в [проверке Toolpulse](https://toolpulse.avanciq.com/v1/check?server=io.linnex/linnex) от 31 декабря, 08:38 UTC, видны 33 инструмента без входа | Сверить Quick answers, Status и [публичный JSON](https://toolpulse.avanciq.com/api/servers/io-linnex-linnex-9e6c6e.json) после обновления. В них пока результат 21 декабря — HTTP 401 и 0 инструментов. [Переписка](#письма) |
| [APIs.io](https://apis.io/providers/linnex-io/) | 31 декабря в [apis.yml](https://artifacts.apis.io/linnex-io/apis.yml) уже есть `https://linnex.io/mcp` и новая инструкция. На странице поставщика и в [карточке MCP](https://apis.io/servers/linnex-io/linnex-mcp-server/) пока осталось `/flows/api/v1/mcp` | [Изменение принято](#письма), проверить 4 января |

[Отчёт AgentBouncer](https://agentbouncer.io/en/scan/linnex-io-mcp) от 28 декабря, 11:44 UTC — 100/100, A+, 236 мс, 33 инструмента по профилю 2025-11-25. Это отдельный замер. [IdeaCard](https://ideacard.app/2026-12-21/mcp.html) и [INITE Atlas](https://inite.ai/en/atlas/linnex.io) упоминают Linnex. В число каталогов с проверенным подключением их не включаем.

## Повторная проверка 28 декабря

**26 адресатов и отдельный выпуск Docker.** Отправили 14 форм на 13 площадках, четыре PR, два обращения и письма восьми командам. HubMCP учитывается один раз, хотя есть форма и обращение. В NeuralDeep две заявки. MCP Каталог и allmcp.ru получили одно общее предложение, при этом опубликованы две разные страницы. Публичный контакт — info@linnex.io.

- В 09:12 UTC проверили поиск и модерацию. В 13:13–13:18 повторно проверили открытые источники. По имени Linnex нет результата в [поиске mcpcli](https://mcpcli.ru/api/v1/search?q=linnex), [ProMCP](https://pro-mcp.ru/servers?q=linnex) и [N2J](https://n2j.ru/mcphub?q=linnex). В N2J дата обновления предшествует выпуску.
- 28 декабря URL с Linnex не нашли в картах RusMcp, TopMCP, NeuralDeep, MCPHive, MCPishka, SkillFoxx, Connectors.fun, mcp-katalog.ru и Promptslib. Карточки HubMCP и MCP Servers [подтверждены позже](#опубликовано). Поиск по URL может пропустить карточки с числовым адресом. Отсутствие результата не означает отказа. Публикации на allmcp.ru и mcp-catalog.ru обнаружены после утренней проверки.
- В [выпуск плагинов](https://github.com/zamb124/linnex-plugins/releases/tag/v1.0.6) и [выпуск Docker](https://github.com/zamb124/linnex-plugins/releases/tag/docker-mcp-v1.0.3) добавлены значки со ссылкой на публичный отчёт. В описании плагинов теперь есть и ссылка на Docker. Теги и файлы выпусков не менялись.

## Повторная проверка 31 декабря

- В 18:43 UTC проверены все 13 ссылок раздела «Опубликовано». Двенадцать вернули 200 с упоминанием Linnex. MCP Servers ответил 403 на автоматический запрос, в браузере открылась карточка с командой подключения к https://linnex.io/mcp. На GitHub три PR из раздела MCP и обращение Skilldeck открыты без комментариев. HubMCP №2 закрыто после добавления.

- Проверены ответы на адрес info@linnex.io и в Gmail, включая спам и корзину. В Яндекс Почте и во входящих корпоративных ящиков пользователя, пресс-службы и поддержки других ответов по размещению не нашли. Письма MCP Servers и SkillFoxx относятся к [уже поданным формам](#подтверждения-форм). Уведомление HubMCP относится к [обращению на GitHub](#github).
- В картах RusMcp, TopMCP, NeuralDeep, MCPHive, MCPishka, SkillFoxx и mcp-katalog.ru адреса с Linnex не нашли. Во всех десяти частях карты Connectors.fun нет адресов с Linnex или zamb124. В поиске GitHub MCP, mcpcli, N2J и ProMCP по бренду нет результата. Кабинеты RusMcp и NeuralDeep запросили вход. Решения по заявкам пока неизвестны.
- [GitVerse №36](https://gitverse.ru/marketplace/mcp/pulls/36) открыт. [Автор AgentBouncer](#письма) подтвердил участие в следующем исследовании. В тексте текущей статьи упоминания пока нет.

## Поиск и установка

31 декабря повторно проверили skills.sh, MCP.so, Smithery, N2J и Open VSX. В остальных строках сохранены наблюдения 28 декабря. На 28 декабря подтверждена [установка из собственного репозитория](../../research/linnex-agent-access/mcp-acceptance.md#навыки-106). Наличие в поиске проверяется для каждого каталога отдельно. Следующие наблюдения не прибавляем к числу отправленных заявок.

| Где искали | Результат | Следующий шаг |
|---|---|---|
| [GitHub MCP](https://github.com/mcp?search=linnex) | По запросу `linnex` сервер не найден. В [GitHub Marketplace](https://github.com/marketplace?type=apps&query=linnex) также 0 результатов среди приложений | Повторить поиск по издателю и названию после импорта. Сохранить одно имя в официальном Registry |
| [skills.sh](https://skills.sh/api/search?q=linnex) | В результатах по бренду нет пакета Linnex. Для [linnex-project-handoff](https://skills.sh/api/search?q=linnex-project-handoff) и [linnex-contract-compare](https://skills.sh/api/search?q=linnex-contract-compare) в API по 0 совпадений | Проверять индекс отдельно от установки по прямой ссылке |
| [MCP.so](https://mcp.so/search?q=linnex) | В поиске 0 серверов | Проверить условия добавления удалённого сервера до подачи |
| [Smithery](https://smithery.ai/servers?q=linnex) | В доступном тексте списка нет Linnex. Нельзя подтвердить, что фильтр применился | Проверить выдачу в интерактивном поиске |
| [PlugMCP](https://plugmcp.ai/sitemap.xml) | В четырёх частях карты серверов и навыков нет URL с Linnex. Карта датирована 5 декабря. Поиск вернул 403 | Проверить после следующего обновления карты |
| [Unyly](https://unyly.org/sitemap.xml) | В 26 частях карты серверов и 54 частях карты навыков проверено 392 439 адресов. Совпадений с `linnex` и `zamb124` в URL нет | Проверить импорт из Registry по имени и адресу сервера. Поиск по URL может пропустить карточку с другим названием |
| [N2J](https://n2j.ru/mcphub?q=linnex) | Поиск пуст, дата обновления предшествует выпуску | Повторить после обновления индекса |
| [awesome-remote-mcp-servers](https://github.com/punkpeye/awesome-remote-mcp-servers) | В открытом README подборки punkpeye совпадений с Linnex нет. Это отдельный список от двух открытых PR | Сверить критерии Glama и проверку запуска перед подачей |
| [Open VSX](https://open-vsx.org/api/-/search?query=linnex) | В полученных результатах нет совпадения по бренду. [Visual Studio Marketplace](https://marketplace.visualstudio.com/search?term=linnex&target=VSCode) загрузил только оболочку поиска | Проверять расширения отдельно от удалённого подключения MCP |

**Каталоги редакторов.** Для Codex, Claude Code, Copilot, Antigravity и Gemini CLI есть результаты прямой установки. Версия portable — 1.0.6, Claude и Cursor — 1.0.7, Gemini — 1.0.3. Для официальных каталогов OpenAI, Anthropic, Cursor, Cline и Kiro в журнале нет подтверждения публикации. Порядок проверки остальных клиентов и отдельные условия облачного входа приведены в [карте каналов](../../../.cursor/skills/agent-distribution/channels.md).

## Что проверено на стороне Linnex

- В 18:42 UTC 31 декабря для второго действующего поддомена компании и главного адреса подтверждены 200, 202, 200 для рукопожатия, уведомления и списка инструментов. Все 33 определения полностью совпали, следующей страницы нет. Список инструментов не подтверждает доступ к данным по OAuth.

- 31 декабря в 18:34:24 и 18:34:33 UTC на `linnex.io/mcp` и `system.linnex.io/mcp` без входа получены HTTP 200, 202 и 200 на `initialize`, `notifications/initialized` и `tools/list`. Версия 2025-11-25. По 33 уникальных имени, в том числе `rag_search` и `networkle_memory_recall`. В 18:15 на system ещё был 422. У буквального адреса `company.linnex.io/mcp` в 18:34:33 HTTP 404 на инициализации. В 18:39 UTC повторный POST `initialize` дал 200 на основном адресе и system, 404 на company. Это [пример имени](../../research/linnex-agent-access/mcp-acceptance.md), исключённый из подсчёта доступности. [Проверка поддомена](../../../core/middleware/auth/company_resolver.py#L332) возвращает 404 для неизвестной или неактивной компании. В настройках клиента используйте реальный поддомен. Авторизованные вызовы в этой проверке не выполнялись.
- 31 декабря в 17:37 UTC основной адрес и действующий поддомен компании без входа вернули 200 на `initialize`, 202 на `notifications/initialized` и 200 на `tools/list`. На каждом обнаружены 33 инструмента, включая `rag_search` и `networkle_memory_recall`. В 17:39–17:42 во время релиза основной MCP повторил результат. На поддомене `initialize` и Sync вернули 500, главная и обе инструкции MCP вернули 503. Причина пока неизвестна. В 17:45 основная страница и инструкции снова вернули 200. В 17:48 основной MCP вернул 33 инструмента, на том же поддомене компании инициализация и Sync по-прежнему вернули 500. В 18:00 на поддомене получен 422. Flows вернул ошибку проверки поля `current_month_spent` со значением `null`. На основном адресе повторно обнаружены все 33 инструмента. Распространять результат на все компании оснований нет. В [AI Catalog](https://linnex.io/.well-known/ai-catalog.json) одна запись, [описание сервера](https://linnex.io/mcp/server-card) и [схемы](https://linnex.io/documentation/mcp-tools.json) доступны.
- 28 декабря в 13:06 UTC проверка обоих доменов остановилась по тайм-ауту. В 13:13 UTC повторный аудит на основном адресе и действующем поддомене прошёл полностью. Повторный запуск `make agent-stores-verify` подтвердил метаданные OAuth, каталог, Git и Registry. Первый сбой учитываем отдельно.
- По 16 запросов на домен, 33 инструмента и 20 шаблонов. Схемы обоих профилей совпали с эталоном `d8bdf392`. Простой GET на обоих адресах возвращает 405 с `Allow: POST`. Ссылку для браузера ведём на [инструкцию](https://linnex.io/documentation/mcp/). POST с `initialize`, `tools/list` и `prompts/list` возвращает 200. Защищённые `tools/call` и `prompts/get` без входа возвращают 401. При отдельных проверках без входа обнаружены две разницы с [методикой](https://agentonomika.ru/guides/mcp/mcp-check/). Для неизвестного метода получено 401 вместо 404, при расхождении `Mcp-Name` и имени в `prompts/get` получено 401 вместо 400. Эти случаи пока не входят в 16 штатных проверок.
- В клиенте проверяем [подключение](https://linnex.io/documentation/mcp/) и [сравнение договора с памятью](https://linnex.io/documentation/mcp-prompts/#contract_compare) раздельно. Для второго шага нужны OAuth, разрешённая тестовая коллекция и банк памяти. Из факта обнаружения инструментов нельзя заключить, что клиент успешно выполнил чтение.

## Подтверждения форм

Форма HubMCP учтена вместе с [обращением №2](#github). Обе заявки NeuralDeep приведены в [разделе площадки](#gitverse-neuraldeep-и-docker). [MCP Каталог с опубликованной карточкой](https://mcp-catalog.ru/servers/linnex-mcp) и [Каталог MCP, принимающий форму](https://mcp-katalog.ru/suggest), принадлежат разным доменам. Статусы проверяем отдельно.

| Площадка | Заявки от 28 декабря и решения | Что проверить после решения |
|---|---|---|
| [TopMCP](https://topmcp.ru/add-mcp/) | 28 декабря заявка передана на модерацию. Подтверждения публикации пока нет. Указаны основной адрес, пример Claude Code и иконка | Поиск по бренду, поле Endpoint, рабочая команда подключения. Один из источников [исследования](https://habr.com/ru/articles/1125534/) |
| [RusMcp №362](https://rus-mcp.ru/account.html#s/362) | 28 декабря в кабинете — на модерации. При подаче 516 мс, при повторной проверке 322 мс. В деталях заявки 33 инструмента, у каждого есть описание и входная схема. Включена публикация после одобрения | Перепроверить список и карточку. В сводке до модерации отображалось 0. Каталог помечает вариант с обязательным аккаунтом как платный. В описании уточнены условия базового доступа |
| [mcpcli](https://mcpcli.ru/submit) | Заявка сохранена для сверки с документацией поставщика | Сопоставить конфигурацию с Registry. Отдельно проверить возможность публикации связки RAG и Memory |
| [SkillFoxx](https://skillfoxx.ru/submit) | 28 декабря получили письмо о приёме. 31 декабря по ссылке из письма этап «Проверка редактором», `server.json` без ошибок. Решение придёт отдельным письмом. Принято [согласие на обработку данных заявки](https://skillfoxx.ru/consent) для ответа на публичный адрес | Проверить обе языковые версии и ссылку на установку |
| [Connectors.fun](https://connectors.fun/ru/submit) | Сервер принят на проверку. Указаны OAuth, русский язык и необходимость подтверждения изменений | Проверить русскую выдачу и фильтр региона |
| [MCPHive](https://mcphive.ru/submit) | Сайт принял заявку на модерацию | Сопоставить поиск на сайте и [выдачу для агентов](https://mcphive.ru/ai) |
| [ProMCP](https://pro-mcp.ru/submit) | Форма сохранила предложение сервера | Найти по домену и проверить источник |
| [Каталог MCP](https://mcp-katalog.ru/suggest) | Форма подтвердила отправку. Указан открытый репозиторий установки | Проверить, что карточка ведёт на удалённый сервис |
| [MCPishka](https://mcpishka.ru/submit) | На модерации пример проверки срока доставки в своём договоре. Описаны `rag_search` и `networkle_memory_recall` с параметрами по схемам сервера | В категории услуг сверить назначение обоих инструментов, OAuth и источники |
| [MCP Servers](https://mcpservers.org/submit) | Бесплатная заявка в Memory одобрена 29 декабря | [Карточка проверена](#опубликовано). Ожидание решения завершено |
| [PulseMCP](https://www.pulsemcp.com/submit) | 31 декабря открытый поиск вернул 403. Получен [AI Catalog](https://linnex.io/.well-known/ai-catalog.json) с одним сервером. Последний подтверждённый этап — обработка. Официальный MCP-метод `search_servers` по Linnex вернул пустой список и `hasMore=false` | Сверить импорт с Registry, исключить дубли старого адреса |

## GitHub

31 декабря открыты три PR и одно обращение Skilldeck. Комментариев к ним нет. HubMCP закрыл обращение №2 после публикации. В описания PR №1143 и №5239 добавлена ссылка на независимую проверку.

| Обращение | Предмет и проверка |
|---|---|
| [HubMCP №2](https://github.com/hubmcp/awesome-russian-mcp/issues/2) | 28 декабря редакция [подтвердила добавление](https://github.com/hubmcp/awesome-russian-mcp/issues/2#issuecomment-8157351754) и закрыла обращение. В [подборке](https://github.com/hubmcp/awesome-russian-mcp#linnex) Linnex отмечен как официальный. [Форму](https://hubmcp.ru/suggest/) повторно не отправлять. Для уточнений использовать то же обращение |
| [Skilldeck №6](https://github.com/tonyprots/skilldeck-registry/issues/6) | Передача проекта между сессиями. Проверить установку навыка `linnex-project-handoff` из опубликованного каталога |
| [awesome-ru-ai-skills №7](https://github.com/smvlx/awesome-ru-ai-skills/pull/7) | Сравнение договора с памятью. Редактору указано, что версия зафиксирована тегом и манифестом. Ссылка ведёт на `linnex-contract-compare` |
| [sylviangth №1143](https://github.com/sylviangth/awesome-remote-mcp-servers/pull/1143) | Раздел Knowledge & Memory. Статус `UNSTABLE` связан с [запуском счётчика](https://github.com/sylviangth/awesome-remote-mcp-servers/actions/runs/52225990318). GitHub вернул `action_required`. Требуется разрешение сопровождающего репозитория. Ошибок проверки Linnex не зафиксировано |
| [jaw9c №5239](https://github.com/jaw9c/awesome-remote-mcp-servers/pull/5239) | Адрес сервера и подключение Claude. В PR указаны результаты проверки и ограничение по интерактивному входу Claude.ai |

## Письма

Ответили AgentBouncer, редакция «Агентономики», APIs.io и команда Avanciq (Toolpulse). Публикации на allmcp.ru и mcp-catalog.ru подтверждены по самим страницам. Для трёх пилотов подтверждена отправка письма, в доступной переписке ответов пока нет.

| Адресат | Цель и результат |
|---|---|
| [AgentBouncer](https://agentbouncer.io/ru/contact) | Автор подтвердил участие в следующем замере. Ему уже ответили. Обновление [статьи на Хабре](https://habr.com/ru/articles/1125534/) возможно, на момент проверки упоминания Linnex в тексте нет |
| [Агентономика](https://agentonomika.ru/guides/mcp/katalog/linnex/) | Первое письмо на старый домен отклонено с кодом 550. По адресу info@agentonomika.ru редакция подтвердила добавление карточки и файла каталога. Уточнения можно отправить в этой же переписке |
| [Руки](https://ruki.one/catalog) | На support@ruki.one отправлена заявка разработчика в закрытую бету |
| [Блоха](https://bloha.ai/mcp/publish) | На support@bloha.ai предложено проверить интеграцию и OAuth на синтетических данных. Пилот ещё не проведён |
| [Edge AgentHub](https://landing.edgefocus.ru/ru/agenthub-partners/7/) | Через [контакт технологических партнёров](https://edgeivaikin.com/ru/partners/) hello@edgeivaikin.com запрошена проверка совместимости с RAG и памятью. Платные работы не заказаны |
| [APIs.io](https://apis.io/providers/linnex-io/) | Команда проверила получение списка инструментов и поставила в очередь новый адрес, документацию и Registry. Команда планировала обновление 2–3 января 2027 года. На 31 декабря [файл уже исправлен](#опубликовано), отдельного письма о завершении нет. Записи Memory API оставляют без изменений |
| [Toolpulse](https://toolpulse.avanciq.com/s/io-linnex-linnex-9e6c6e/) | 28 декабря запросили повторную проверку через hello@avanciq.com. 31 декабря Avanciq подтвердила, что видит старый результат, и обещала разобраться без указания срока. [Проверка уже проходит](#опубликовано). Осталось синхронизировать разделы карточки и JSON от 28 декабря. Повторное письмо осталось в черновиках |
| [MCP Каталог](https://mcp-catalog.ru/feedback) и [allmcp.ru](https://allmcp.ru/) | Отправлено одно письмо на support@mcp-catalog.ru с просьбой рассмотреть обе площадки. Обе [карточки опубликованы](#опубликовано). Канал принятия решения каждой площадкой не подтверждён |

## GitVerse, NeuralDeep и Docker

| Площадка | Результат | Как проверить |
|---|---|---|
| [GitVerse Marketplace №36](https://gitverse.ru/marketplace/mcp/pulls/36) | Открыт PR из [ветки с тремя файлами](https://gitverse.ru/zambas/mcp/content/linnex-remote-mcp) в `marketplace/mcp:master`. Коммит `dd42a3b`. [Оба манифеста и иконка](../../research/linnex-agent-access/mcp-runet.md#gitverse--конкретный-состав-pr) совпадают с выпуском 1.0.6. В описании PR есть ссылка на проверку AgentBouncer. Требуются одобрения владельцев кода и участника с правами записи | Дождаться слияния. Найти Linnex в [маркетплейсе](https://gitverse.ru/services/marketplace/mcp), проверить категорию и инструкции RU и EN |
| [NeuralDeep](https://neuraldeep.ru/submit) | Площадка дважды подтвердила приём на модерацию. Публичный поиск пока не выдаёт Linnex. Сервер Linnex подан в «Российские», [пакет из 28 навыков](https://github.com/zamb124/linnex-plugins/tree/v1.0.6/plugins/portable/skills) в «утилиты». Анализатор площадки принял `marketplace.json` по пяти проверкам без замечаний | В [каталоге](https://neuraldeep.ru/skills) найти обе записи без входа. Сверить адрес сервера и установку `linnex-project-handoff` и `linnex-contract-compare` |
| [Linnex для Docker MCP Toolkit](https://github.com/zamb124/linnex-plugins/releases/tag/docker-mcp-v1.0.3) | Опубликованы каталог, профиль и SHA256SUMS. Выпуск привязан к коммиту `40b5441`, основная версия плагинов осталась v1.0.6. После скачивания без авторизации контрольные суммы совпали. В чистых профилях Docker MCP Gateway 0.38.0 и 0.44.3 обнаружили по 33 инструмента и 20 шаблонов в режиме `--dry-run` | [Каталог](https://github.com/zamb124/linnex-plugins/releases/download/docker-mcp-v1.0.3/linnex-catalog.yaml) проверен на 0.38.0, [профиль](https://github.com/zamb124/linnex-plugins/releases/download/docker-mcp-v1.0.3/linnex-profile.yaml) на 0.44.3. Вход и первое чтение через Docker требуют отдельной проверки |

Самостоятельный выпуск Linnex устанавливается по [инструкции](https://github.com/zamb124/linnex-plugins/releases/tag/docker-mcp-v1.0.3). [Официальный репозиторий Docker](https://github.com/docker/mcp-registry) архивирован, GitHub отказал в создании PR с HTTP 403. [Проверенная конфигурация для подачи](https://github.com/zamb124/mcp-registry-docker/tree/linnex-remote-mcp/servers/linnex) сохранена на случай возобновления приёма. Появление в каталоге Docker Hub не подтверждено.

## Что осталось

| Площадка | Что блокирует прямую отправку |
|---|---|
| [Promptslib](https://promptslib.org/ru/mcp/submit) | 31 декабря форма открывается, HTTP 200. Сайт просит войти и прислать ссылку с коротким описанием. Новую учётную запись не создавали, заявка не отправлена |

## Кандидаты

[Новые направления 31 декабря](../market-ru.md) включают Скилловик, Искру и условия подготовки навыка для AgentHere.

В этих группах у Linnex пока нет подтверждения отдельной заявки или публикации. Подробные требования сохраняем в исследовании. До согласования пилота или отправки формы эти площадки не входят в число адресатов.

28 декабря в 13:34 UTC проверили ещё несколько открытых источников. В картах [AgentHere](https://agenthere.ru/sitemap.xml), [SkillMP](https://skillmp.ru/sitemap.xml), [RULLM](https://rullm.org/sitemap.xml), на страницах [MCP Doc Russia](https://mcpdoc.ru/russia/catalog/), [Cloud.ru](https://cloud.ru/marketplace/mcp-servers), [BotB2B](https://botb2b.ru/mcp), [Growo](https://growoai.ru/mcp/), [Cheesecake Cloud](https://cheesecake.team/marketplace/mcp) и в [перечне коннекторов AgiMate](https://github.com/AgiMateIo/agimate-backend/tree/master/services/control-api/src/main/resources/seed/connectors/mcp) в доступном тексте не нашли Linnex. Для [MCP Market RU](https://mcpdb.ru/submit) не установилось соединение TLS, для [АИ Шлюза](https://aishlyuz.ru/mcp) прокси вернул 502.

| Направление | Что осталось | Где смотреть условия |
|---|---|---|
| Навыки | Проверить отдельную связку mcpcli, навык для SkillFoxx, формат AgentHere, условия SkillMP и RULLM. По серверам в mcpcli и SkillFoxx формы уже приняты | [Галереи навыков](../../research/linnex-agent-access/mcp-runet.md#где-разместить-именно-наборы-инструментов) |
| Российские клиенты | Сначала проверить вход и чтение в Shtab AI, «Сам Решу» и Суперинтеллекте. Остальные клиенты пока в плане. Письма в «Руки», «Блоху» и Edge AgentHub учтены отдельно | [Сценарии по клиентам](../../research/linnex-agent-access/mcp-runet.md#российские-клиенты-и-партнёрства) |
| Облака и банки | Для Timeweb, Яндекса, Cloud.ru и GigaChat требуется пилот или согласование условий. В документации Т-Банка описаны собственные MCP банка | [Условия интеграций](../../research/linnex-agent-access/mcp-distribution.md#3-российские-облака-платформы-и-банки) |
| Другие площадки | Проверить лицензию, возможность работы с удалённым сервисом и приём внешних поставщиков. Отдельно оценить платные предложения | [Рунет](../../research/linnex-agent-access/mcp-runet.md#отдельная-очередь-и-ограничения) и [международные площадки](../../research/linnex-agent-access/mcp-distribution.md#сначала-снять-ограничения) |

## Контроль публикации

1. **После релиза 31 декабря.** Повторить проверку главной страницы, обеих инструкций и MCP на двух доменах. Сверить обновление Toolpulse, импорт PulseMCP, обе заявки NeuralDeep и счётчик RusMcp. Сначала искать по имени и адресу, чтобы избежать дублей.
2. **4 января 2027 года.** Проверить карточку и файл APIs.io после обещанного выпуска. Для новых страниц записать видимость по бренду и запросам «MCP поиск по документам», «память ИИ-агента». Отдельно проверить Яндекс и рабочее подключение.
3. **11 января 2027 года.** Проверить открытые PR, Skilldeck и заявки без решения, включая SkillFoxx. По [сценарию приёмки](../../research/linnex-agent-access/mcp-acceptance.md) записать результат авторизованного чтения с тестовыми данными.
