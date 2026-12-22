# Каналы распространения

Проверяй требования площадки при каждом выпуске. Поддержка подключения по URL, наличие пакета и публичный листинг требуют отдельных проверок. Для каждого публичного адреса используй только сведения из кабинета издателя или доступной карточки. На вторичных доменах устанавливай подключение из самой компании.

| Канал | Что выпускает Linnex | Как подтвердить результат |
|---|---|---|
| [Codex](https://developers.openai.com/plugins/build/plugins) | Git-каталог с `plugins/portable` | Проверь `codex plugin marketplace add` и установку `linnex@linnex-plugins`. Для [публичной заявки](https://developers.openai.com/plugins/deploy/submission) после проверки возврата OAuth загрузи `openai.zip`, проверь OAuth в кабинете, подготовь демонстрацию и материалы ревью. После одобрения отдельно проверь публикацию и поиск. |
| [GitHub Copilot CLI](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) | Манифест GitHub с тем же `plugins/portable` | Для установки из Desktop нужна команда `copilot`, авторизация запускается в клиенте через [`/mcp auth linnex`](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference). Для проверки пакета добавь Git-каталог, выполни `copilot plugin install linnex@linnex-plugins`. Проверь вывод установки и `copilot plugin list`. Предупреждение `Skipped MCP server` означает отказ даже при коде 0. Для [Awesome Copilot](https://github.com/github/awesome-copilot/blob/main/CONTRIBUTING.md) проверь лицензию и критерии подачи, закрепи тег и SHA пакета, найди существующую заявку и используй форму external plugin. |
| [Antigravity](https://antigravity.google/docs/build-plugins/) | `plugins/portable` | Проверь `agy plugin validate portable.zip`, установи каталог `agy plugin install marketplace/plugins/portable`. Проверь включение `enable-agent-plugins-spec`, наличие MCP и реальное чтение. |
| [Claude Code](https://code.claude.com/docs/en/plugins/publish) | Git-каталог и `claude.zip` | Проверь `claude plugin validate --strict --profile directory` на папке `plugins/claude`. Установи через собственный каталог. Для официального каталога пройди отдельную подачу из документации Anthropic. Проверь доступность новой версии в чистом профиле. |
| [Cursor](https://github.com/cursor/plugin-template) | Метаданные репозитория, `cursor.zip` и ссылка из Linnex | Проверь подключение в приложении. Подавай выделенный публичный репозиторий через [кабинет](https://cursor.com/marketplace/publish) с учётом [условий](https://cursor.com/marketplace-publisher-terms). Проверь принятую ревизию. Проверка Cursor Agent не подтверждает возврат OAuth в редакторе. |
| [Gemini CLI](https://geminicli.com/docs/extensions/releasing/) | `gemini-extension.json` в корне Git-каталога | Проверь установку через `gemini extensions install` и список серверов. Для индексации нужен публичный GitHub-репозиторий с темой `gemini-cli-extension`. После индексации найди карточку. |
| [MCP Registry](https://modelcontextprotocol.io/registry/quickstart) | `server.json`, имя `io.linnex/linnex` | Проверь активную версию, издателя и адрес. Частные галереи и [каталог GitHub](https://docs.github.com/en/copilot/concepts/customizations/mcp) проверяй независимо. |
| [VS Code](https://code.visualstudio.com/api/extension-guides/ai/mcp) | Ссылка установки и [общий пакет](https://code.visualstudio.com/docs/agents/reference/agent-plugin-reference) | Проверь [ссылки на плагин](https://code.visualstudio.com/docs/agent-customization/agent-plugins) для Stable и Insiders из README. На macOS проверь, что `code` принадлежит Visual Studio Code. Cursor может установить одноимённую ссылку. Проверь адрес в окне установки, OAuth в настольном редакторе и запрос каталога. Отдельно проверь обнаружение в активной галерее. Не создавай VSIX только для регистрации URL. |
| [Zed](https://zed.dev/docs/ai/mcp) | JSON с `context_servers` | Перед планированием заявки проверь [ограничения публикации](https://zed.dev/docs/extensions/publishing/prerequisites). При приостановленном приёме новых MCP-расширений используй настройку удалённого сервера. Проверь фактическую доступность реестра в редакторе. |
| [OpenCode](https://opencode.ai/docs/mcp-servers/) | Установка клиентом Linnex или штатная команда удалённого MCP | Проверь занятое имя, первый вход и повторное подключение. Не заменяй пользовательскую конфигурацию без согласия. |
| [LM Studio](https://lmstudio.ai/docs/app/mcp/deeplink) | Общая локальная ссылка в Desktop и браузере | Декодируй config и сверь единственное поле url. В установленном приложении проверь [OAuth](https://lmstudio.ai/docs/integrations/mcp-remote), первое чтение и отзыв. |
| [Kiro](https://kiro.dev/docs/mcp/share/) | Из приложения и веба открывается локальная ссылка Kiro с JSON текущей компании | Для [Amazon Q CLI](https://docs.aws.amazon.com/amazonq/latest/qdeveloper-ug/upgrade-to-kiro.html) после перехода на Kiro используй этот же путь в IDE. Проверь подтверждение и локальный возврат в IDE. [Заявка в Kiro Registry](https://kiro.dev/registry/submit/?type=mcp) требует открытого GitHub и принятия условий издателя. |
| [JetBrains AI Assistant](https://www.jetbrains.com/help/ai-assistant/mcp.html) и [Warp](https://docs.warp.dev/agents/capabilities/mcp/) | Общая кнопка JSON с `mcpServers` | Сохрани соседние записи. Проверь локальный OAuth и первое чтение отдельно для каждого клиента. |
| [Cline](https://docs.cline.bot/mcp/configuring-mcp-servers) | Фрагмент JSON с явным `streamableHttp` | Проверь HTTP, выдачу прав и чтение. Заявка в каталог подаётся отдельно. |
| [Gemini Code Assist в VS Code](https://docs.cloud.google.com/gemini/docs/codeassist/use-agentic-chat-pair-programmer) | JSON с `httpUrl` для `~/.gemini/settings.json` | Сохрани остальные настройки. Проверь MCP в агентном режиме, отдельно от Gemini CLI. |
| [Continue](https://docs.continue.dev/customize/deep-dives/mcp) | Общий JSON с JetBrains AI и Warp | Для Continue файл в `.continue/mcpServers/`. |
| [Devin CLI](https://docs.devin.ai/cli/extensibility/plugins/overview) и [Devin Local в Desktop](https://docs.devin.ai/desktop/devin-local/customizations) | Тот же JSON для `~/.config/devin/mcp_config.json`, общий пакет Agent Plugins | Проверь `devin mcp get linnex` и `devin mcp login linnex`. Команда добавления может молча заменить адрес. Установку пакета проверяй после входа в Devin. |
| [Kilo Code](https://kilo.ai/docs/automate/mcp/using-in-kilo-code) | JSON для раздела `mcp`, транспорт `remote` | Проверь `kilo mcp auth linnex` и запрос каталога. Заявка в [Marketplace](https://kilo.ai/docs/customize/marketplace) отдельно. |
| [Mistral Vibe](https://docs.mistral.ai/vibe/code/cli/mcp-servers) | Штатная команда из раздела `commands` | Проверь запись OAuth в конфигурации и вход. Параметр `--no-login` используется только при проверке регистрации. |
| Другие клиенты MCP | URL из открытой компании | До проверки входа и каталога действий фиксируй статус «совместимость не проверена». |

## Установщики и клиентские пакеты

| Канал | Источник | Подтверждение |
|---|---|---|
| Desktop | `desktop-v<версия>` в [Releases](https://github.com/zamb124/linnex-plugins/releases) | Сверь 7 установщиков по исходному релизу и скачай без входа. Публикуй сведения о подписи отдельно по ОС. |
| [Homebrew](https://docs.brew.sh/Tap-Trust) | [Собственный tap](https://github.com/zamb124/homebrew-linnex) | Перенеси только сгенерированный cask. Проверь `brew install --cask zamb124/linnex/linnex-desktop` в чистом профиле. Не меняй существующее приложение и доверие пользователя. |
| [ACP Registry](https://github.com/agentclientprotocol/registry/blob/main/CONTRIBUTING.md) | `acp-v<версия>`, один sidecar от Desktop для каждой архитектуры | Сверь архивы, проверь запуск и вход. Обновляй [текущую заявку](../../../docs/publications/acp-registry/README.md). |
| CLI, Python и TypeScript | `sdk-v<версия>` | Проверь установку обоих архивов. Учитывай [PyPI](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) и [npm](https://docs.npmjs.com/trusted-publishers/) только после появления доступной версии в самом реестре. |

После публикации выполни `uv run python -m deploy.scripts.agent_packages --output <каталог сборки> --verify-public <тег>`. Команда сравнит скачанные файлы, включая `SHA256SUMS`, с исходным результатом сборки. Для возобновления сверяй состояние черновика и хеш каждого загруженного файла. Догружай только отсутствующие файлы. При конфликте остановись до публикации.

В Homebrew проверь `brew livecheck --cask zamb124/linnex/linnex-desktop`. Должна определяться версия тега `desktop-v…`. Для правки рецепта без изменения приложения обновляй только tap. Сохраняй выпущенные файлы и контрольные суммы неизменными.

## Публичные каталоги

Сверено 20.12.2026. Для приоритета см. [опрос разработчиков](https://survey.stackoverflow.co/2026/ai/data/ai-code-agent). Различай Gemini Code Assist и Gemini CLI. Для клиентов с поддержкой [Agent Plugins](https://agent-plugins.org/) сначала проверяй общий пакет и опубликованный адрес. Для новых IDE без поддержки формата начинай с удалённого MCP.

- [Общий репозиторий MCP](https://github.com/modelcontextprotocol/servers/blob/main/CONTRIBUTING.md) направляет сторонние серверы в MCP Registry. Заявку в README не создавай. В [GitHub MCP](https://github.com/mcp) проверь фактический поиск по Linnex. Повторная доставка в MCP Registry должна проверить версию через открытый API. Совпадение версии при отличающемся манифесте, снятый статус или более новая публикация останавливают выпуск.
- [Docker MCP](https://github.com/docker/mcp-registry/blob/main/CONTRIBUTING.md) требует совместимого входа через их клиент. До проверки адреса возврата и теста в Desktop не подавай. [Cline](https://github.com/cline/mcp-marketplace) принимает предложения по правилам площадки. [Awesome MCP Servers](https://github.com/punkpeye/awesome-mcp-servers/blob/main/CONTRIBUTING.md) требует проверить критерии Glama и обратную ссылку. Не обещай индексирование, не добавляй чужие значки без проверки.
- При подготовке карточки сверь опубликованную версию с `marketplace/agent-stores.json`, добавь ссылку https://linnex.io и результат одного проверяемого сценария. Публичные описания проходят проверку [marketer](../marketer/SKILL.md). Не копируй маркетинговый текст в отдельные файлы каталога вручную.

## Облачные клиенты

- [ChatGPT и каталог плагинов OpenAI](https://developers.openai.com/plugins/deploy/submission) требуют проверки [облачного возврата OAuth](https://developers.openai.com/plugins/build/auth). Проверка Codex CLI локально не подтверждает вход в ChatGPT. До подачи прогони [пять положительных и три отрицательных сценария](../../../docs/research/linnex-agent-access/connect.md#проверка-для-каталогов), подготовь видео и изолированный тестовый аккаунт. Данные входа передавай только через кабинет.
- [Claude Desktop и Claude в браузере](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) подключают удалённый сервер через коннектор. Проверь тип регистрации, адрес возврата и обновление токена. Результаты установки пакета Claude Code учитывай отдельно.
- Для [Docker MCP](https://docs.docker.com/ai/mcp-catalog-and-toolkit/faqs/) проверь требования к удалённым серверам и совместимость OAuth до открытия PR. Для Zed отслеживай [переход на реестр](https://zed.dev/docs/extensions/publishing/prerequisites).

## Границы совместимости

Локальные клиенты возвращаются на точный адрес loopback. Для ChatGPT и Claude выбери OAuth и автоматическую регистрацию (DCR). В разделе `hosted` [общего реестра](../../../core/identity/mcp_clients.json) указаны точные адреса возврата. Открой подключения по HTTPS, проверь название сервиса, предупреждение о передаче данных, отказ, выдачу доступа только на чтение, обновление и отзыв. Повтори в каждом клиенте. Проверка через HTTP-тесты не подтверждает готовность к модерации. Если каталог требует другой callback, статический ключ или иной способ регистрации, останови выпуск для этой поверхности. Запиши требование и ссылку на официальную спецификацию. Не маскируй проблему отключением OAuth или переносом токена в манифест.

## Очередь проверок

Приоритет сверяй с [опросом разработчиков Stack Overflow](https://survey.stackoverflow.co/2026/ai/data/ai-code-agent) и фактическими запросами пользователей Linnex. Проценты опроса отражают ответы его участников. Наличие манифеста не подтверждает установку.

1. Для Claude Code, GitHub Copilot, Codex, Cursor и Antigravity сначала доведи существующие пакеты до первого чтения из публичного каталога. Для Cursor отдельно проверь установку в редакторе. Для Antigravity отдельно проверь включение MCP из пакета.
2. Следующими проверь Gemini Code Assist именно в редакторе, OpenCode, JetBrains AI, Devin Desktop после перехода с Windsurf, Warp и Cline. Если хватает штатной установки удалённого MCP, сохраняй единый сервер и один механизм выпуска.
3. Для [Pi](https://pi.dev/packages/pi-mcp-extension) сначала оцени доступ через существующий MCP-клиент. Не устанавливай стороннее расширение автоматически. Для [Replit Agent](https://docs.replit.com/features/mcp/overview) и [Google Jules](https://jules.google/docs/) проверь поддержку произвольного удалённого сервера, регистрацию и документированный адрес возврата. Для [Tabnine](https://docs.tabnine.com/main/getting-started/tabnine-agent/mcp-intro-and-setup) проверь вход без ручного секрета. До проверки не добавляй кнопки и не заявляй совместимость.

## Добавление площадки

1. Проверь, какую задачу пользователя не закрывают существующие способы подключения. При поддержке общего реестра сначала проверь поиск и установку из него.
2. При необходимости особого формата добавь преобразование в [общий сборщик](../../../deploy/scripts/agent_stores.py). Не храни отдельный каталог инструментов. Укажи в этой таблице официальный маршрут подачи и доказательство успешной установки.
3. Проверь первую публикацию, повтор без изменения, выпуск новой версии, отказ при конфликте, сохранение сторонних настроек, отзыв и повторную авторизацию. Для автоматической доставки нужен официальный способ подтвердить результат повторного запуска.
