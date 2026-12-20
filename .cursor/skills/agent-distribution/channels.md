# Каналы распространения

Проверяй требования площадки при каждом выпуске. Поддержка подключения по URL, наличие пакета и публичный листинг требуют отдельных проверок. Для каждого публичного адреса используй только сведения из кабинета издателя или доступной карточки. На вторичных доменах устанавливай подключение из самой компании.

| Канал | Что выпускает Linnex | Как подтвердить результат |
|---|---|---|
| [Codex](https://developers.openai.com/plugins/build/plugins) | Git-каталог с `plugins/portable` | Проверь `codex plugin marketplace add` и установку `linnex@linnex-plugins`. Для [публичной заявки](https://developers.openai.com/plugins/deploy/submission) после проверки возврата OAuth загрузи `openai.zip`, проверь OAuth в кабинете, подготовь демонстрацию и материалы ревью. После одобрения отдельно проверь публикацию и поиск. |
| [GitHub Copilot CLI](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) | Манифест GitHub с тем же `plugins/portable` | Добавь Git-каталог, выполни `copilot plugin install linnex@linnex-plugins`. Проверь вывод установки и `copilot plugin list`. Предупреждение `Skipped MCP server` означает отказ даже при коде 0. Для [Awesome Copilot](https://github.com/github/awesome-copilot/blob/main/CONTRIBUTING.md) проверь лицензию и критерии подачи, закрепи тег и SHA пакета, найди существующую заявку и используй форму external plugin. |
| [Antigravity](https://antigravity.google/docs/build-plugins/) | `plugins/portable` | Проверь `agy plugin validate portable.zip`, установи каталог `agy plugin install marketplace/plugins/portable`. Проверь включение `enable-agent-plugins-spec`, наличие MCP и реальное чтение. |
| [Claude Code](https://code.claude.com/docs/en/plugins/publish) | Git-каталог и `claude.zip` | Проверь `claude plugin validate --strict --profile directory` на папке `plugins/claude`. Установи через собственный каталог. Для официального каталога пройди отдельную подачу из документации Anthropic. Проверь доступность новой версии в чистом профиле. |
| [Cursor](https://github.com/cursor/plugin-template) | Метаданные репозитория, `cursor.zip` и ссылка из Linnex | Проверь подключение в приложении. Подавай выделенный публичный репозиторий через [кабинет](https://cursor.com/marketplace/publish) с учётом [условий](https://cursor.com/marketplace-publisher-terms). Проверь принятую ревизию. Проверка Cursor Agent не подтверждает возврат OAuth в редакторе. |
| [Gemini CLI](https://geminicli.com/docs/extensions/releasing/) | `gemini-extension.json` в корне Git-каталога | Проверь установку через `gemini extensions install` и список серверов. Для индексации нужен публичный GitHub-репозиторий с темой `gemini-cli-extension`. После индексации найди карточку. |
| [MCP Registry](https://modelcontextprotocol.io/registry/quickstart) | `server.json`, имя `io.linnex/linnex` | Проверь активную версию, издателя и адрес. Частные галереи и [каталог GitHub](https://docs.github.com/en/copilot/concepts/customizations/mcp) проверяй независимо. |
| [VS Code](https://code.visualstudio.com/api/extension-guides/ai/mcp) | Ссылка установки и [общий пакет](https://code.visualstudio.com/docs/agents/reference/agent-plugin-reference) | На macOS проверь, что `code` принадлежит Visual Studio Code. Cursor может установить одноимённую ссылку. Проверь адрес в окне установки, OAuth в настольном редакторе и запрос каталога. Отдельно проверь обнаружение в активной галерее. Не создавай VSIX только для регистрации URL. |
| [Zed](https://zed.dev/docs/ai/mcp) | Удалённый сервер по URL | Перед планированием заявки проверь [ограничения публикации](https://zed.dev/docs/extensions/publishing/prerequisites). При приостановленном приёме новых MCP-расширений используй настройку удалённого сервера. Проверь фактическую доступность реестра в редакторе. |
| [OpenCode](https://opencode.ai/docs/mcp-servers/) | Установка клиентом Linnex или штатная команда удалённого MCP | Проверь занятое имя, первый вход и повторное подключение. Не заменяй пользовательскую конфигурацию без согласия. |
| [JetBrains AI Assistant](https://www.jetbrains.com/help/ai-assistant/mcp.html) и другие клиенты MCP | Адрес из открытой компании | Проверь транспорт, разрешения организации, локальный возврат OAuth и чтение. До успешного теста фиксируй статус «совместимость не проверена». |

## Публичные каталоги

Сверено 20.12.2026. Для приоритета см. [опрос разработчиков](https://survey.stackoverflow.co/2026/ai/data/ai-code-agent). Различай Gemini Code Assist и Gemini CLI. Для клиентов с поддержкой [Agent Plugins](https://agent-plugins.org/) сначала проверяй общий пакет и опубликованный адрес. Для новых IDE без поддержки формата начинай с удалённого MCP.

- [Общий репозиторий MCP](https://github.com/modelcontextprotocol/servers/blob/main/CONTRIBUTING.md) направляет сторонние серверы в MCP Registry. Заявку в README не создавай. В [GitHub MCP](https://github.com/mcp) проверь фактический поиск по Linnex.
- [Docker MCP](https://github.com/docker/mcp-registry/blob/main/CONTRIBUTING.md) требует совместимого входа через их клиент. До проверки адреса возврата и теста в Desktop не подавай. [Cline](https://github.com/cline/mcp-marketplace) принимает предложения по правилам площадки. [Awesome MCP Servers](https://github.com/punkpeye/awesome-mcp-servers/blob/main/CONTRIBUTING.md) требует проверить критерии Glama и обратную ссылку. Не обещай индексирование, не добавляй чужие значки без проверки.
- При подготовке карточки сверь опубликованную версию с `marketplace/agent-stores.json`, добавь ссылку https://linnex.io и результат одного проверяемого сценария. Публичные описания проходят проверку [marketer](../marketer/SKILL.md). Не копируй маркетинговый текст в отдельные файлы каталога вручную.

## Границы совместимости

Linnex принимает точные локальные адреса возврата. Если каталог требует облачный callback, статический ключ или иной способ регистрации, останови выпуск для этой поверхности. Запиши требование и ссылку на официальную спецификацию. Не маскируй проблему отключением OAuth или переносом токена в манифест.

## Добавление площадки

1. Проверь, какую задачу пользователя не закрывают существующие способы подключения. При поддержке общего реестра сначала проверь поиск и установку из него.
2. При необходимости особого формата добавь преобразование в [общий сборщик](../../../deploy/scripts/agent_stores.py). Не храни отдельный каталог инструментов. Укажи в этой таблице официальный маршрут подачи и доказательство успешной установки.
3. Проверь первую публикацию, повтор без изменения, выпуск новой версии, отказ при конфликте, сохранение сторонних настроек, отзыв и повторную авторизацию. Для автоматической доставки нужен официальный способ подтвердить результат повторного запуска.
