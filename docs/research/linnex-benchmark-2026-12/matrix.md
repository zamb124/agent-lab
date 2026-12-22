# Linnex и другие платформы. Проверка по сценариям

[Выводы и приоритеты](README.md) · [Матрица для фильтрации](matrix.csv) · [Протокол сравнения](pilot.md)

Срез 17.12.2026, ревизия `1f5f78354`. Ссылки на код относятся к этой ревизии. Для конкурентов приведены ближайшие документированные возможности. Целевые проверки сформулированы для Linnex. Они могут объединять несколько ориентиров и не являются заявлением, что все конкуренты проходят тест.

«Есть» означает наличие механизма. «Граница» указывает на явное ограничение конкретного пути. «Частично» означает, что есть составляющие, но я не подтвердил готовый сценарий целиком. «Не найдено» относится к проверенным модулям и не исключает внешнюю реализацию. «Проверить» требует испытания. Приоритеты относятся к модели продаж российским средним компаниям. «Сейчас» включает короткие проверки гипотез, а не обязательство одновременно написать двенадцать функций.

- [Управление агентами и автоматизация](#group-1) · 11
- [Доступ, контроль данных и эксплуатация](#group-2) · 11
- [Знания, память, документы и аналитика](#group-3) · 10
- [NetWorkle, поддержка и продажи](#group-4) · 11
- [Совместная работа, клиенты и интеграции](#group-5) · 10
- [Торговля, склад и доставка](#group-6) · 9

<a id="group-1"></a>
## Управление агентами и автоматизация

<a id="A01"></a>
### A01 · Агент как исполнитель

**Есть** · Сохранить

**Linnex.** У агента есть пользователь, входящие из Sync и назначенных задач, запись результата и ошибки. Дочерний агент доступен по A2A. [employee_inbox_service.py#L58](../../../apps/flows/src/services/employee_inbox_service.py#L58) · [flow_employee.mdc](../../../.cursor/rules/flow_employee.mdc) · [a2a.mdc](../../../.cursor/rules/a2a.mdc)

**Ориентиры.** [Cloud.ru · объединение AI-агентов](https://cloud.ru/docs/ai-agents/ug/topics/guides__create-assistant) · [GigaChat · навыки экспертов и агенты](https://b2b.giga.chat/)

Считать результатом закрытое поручение. Наличие нескольких агентов само по себе уже встречается в РФ.

**Как проверить.** Назначить через доску, дописать условие в чате, передать человеку. Сохранить автора, историю и одну задачу.

<a id="A02"></a>
### A02 · Диалог превращается в регрессионный тест

**Есть** · Сохранить

**Linnex.** Есть создание кейса из диалога, трассы, наблюдения монитора и прошлого прогона. Есть рубрики, аннотации, сравнение и пороги. [lab_service.py#L672](../../../apps/flows/src/evaluation/lab_service.py#L672) · [lab_service.py#L1390](../../../apps/flows/src/evaluation/lab_service.py#L1390) · [flows.mdc](../../../.cursor/rules/flows.mdc)

**Ориентиры.** [LangSmith · оценка на наборах и рабочем трафике](https://docs.langchain.com/langsmith/evaluation-types) · [Yandex Cloud · методика мониторинга и выборка трасс](https://yandex.cloud/ru/blog/features-of-observability)

Повторно строить лабораторию не нужно. Проверить долю реальных ошибок, которые команда воспроизводит без программиста.

**Как проверить.** Из неверного ответа сделать тест, показать провал старой версии и успех исправленной на тех же входах.

<a id="A03"></a>
### A03 · Обязательная проверка перед выпуском

**Частично** · Сейчас

**Linnex.** Сервис записи проверяет версию и интерфейс, закрепляет программы, сохраняет конфигурацию. В этом пути нет условия по результату Evaluation Lab. [flow_write_service.py#L105](../../../apps/flows/src/services/flow_write_service.py#L105) · [lab_service.py#L1390](../../../apps/flows/src/evaluation/lab_service.py#L1390) · [lab_service.py#L2280](../../../apps/flows/src/evaluation/lab_service.py#L2280) · [flows.mdc](../../../.cursor/rules/flows.mdc)

**Ориентиры.** [Dialogflow CX · тесты до развёртывания, Pre-GA](https://docs.cloud.google.com/dialogflow/cx/docs/concept/continuous-tests?hl=en) · [Dialogflow CX · версии, среды и возврат](https://docs.cloud.google.com/dialogflow/cx/docs/concept/version)

Порог может быть рассчитан отдельно. Нужна привязка успешного прогона к точному кандидату на выпуск во всех путях активации.

**Как проверить.** Красный результат и зелёный результат другой редакции блокируют активацию. Черновик можно сохранить. Проверить API и повторную установку.

<a id="A04"></a>
### A04 · Безопасная смена версии

**Частично** · Затем

**Linnex.** Ветки, история, контроль base_version и отмена собственной неудачной записи уже есть. [flow_config.py#L714](../../../apps/flows/src/models/flow_config.py#L714) · [flows.mdc](../../../.cursor/rules/flows.mdc) · [flows_runtime.mdc](../../../.cursor/rules/flows_runtime.mdc)

**Ориентиры.** [Dialogflow CX · доля трафика и поэтапный запуск](https://docs.cloud.google.com/dialogflow/cx/docs/concept/experiments) · [Dialogflow CX · версии, среды и возврат](https://docs.cloud.google.com/dialogflow/cx/docs/concept/version)

Назначение доли новых сессий версии, критерии остановки и возврат трафика не подтверждены. Откат записи не отменяет внешние действия.

**Как проверить.** Направить 5% новых диалогов на кандидата. При росте ошибок остановить приток, старые сессии продолжить на исходной версии.

<a id="A05"></a>
### A05 · Перенос между тестовой и рабочей средой

**Частично** · Затем

**Linnex.** Есть файлы конфигурации, зависимости, CLI и секреты отдельно от графа. [flows.mdc](../../../.cursor/rules/flows.mdc) · [sdk.mdc](../../../.cursor/rules/sdk.mdc) · [configuration.mdc](../../../.cursor/rules/configuration.mdc)

**Ориентиры.** [n8n · перенос процессов через Git](https://docs.n8n.io/source-control-environments/create-environments/) · [ELMA365 · экспорт зависимого решения](https://2025-10.help.elma365.com/platform/export-solution-file.html)

Нужен проверяемый перенос конкретной сборки с сопоставлением подключений, списком изменений и утверждением вторым человеком.

**Как проверить.** Перенести с тестовой почты на рабочую, показать незаполненные связи, исключить перенос паролей и сравнить версии.

<a id="A06"></a>
### A06 · Проверка триггера до результата

**Граница** · Сейчас

**Linnex.** Операция test возвращает результат InputMapper. Исполнение агента и отправка результата находятся в другом пути. [trigger_operations.py#L363](../../../apps/flows/realtime/trigger_operations.py#L363) · [triggers_runtime_matrix.md](../../../apps/flows/docs/triggers_runtime_matrix.md)

**Ориентиры.** [Power Automate · выполнение и история проверки](https://learn.microsoft.com/en-us/power-automate/guidance/coding-guidelines/test-cloud-flows)

Успех такой проверки не доказывает, что будет создана задача или доставлен ответ. Разделить проверку полей и пробный запуск.

**Как проверить.** Некорректный получатель проходит сопоставление полей, но пробный запуск показывает ошибку доставки. Реальному клиенту ничего не ушло.

<a id="A07"></a>
### A07 · Экран руководителя процесса

**Частично** · Затем

**Linnex.** Исполнение хранит события, попытки, снимки и возобновление. Есть задачи, трассы и сессии. [flows_runtime.mdc](../../../.cursor/rules/flows_runtime.mdc) · [tracing.mdc](../../../.cursor/rules/tracing.mdc) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [ELMA365 · монитор и карта экземпляра](https://elma365.com/ru/help/platform/360010403439.html)

Для директора нужен поиск по номеру заявки с текущим шагом, сроком, ответственным и зависимыми процессами сразу по всем запускам.

**Как проверить.** Найти все закупки у финансового директора дольше суток, открыть причину и перейти к карточке согласования.

<a id="A08"></a>
### A08 · Исправление сбоя без повторной операции

**Частично** · Сейчас

**Linnex.** Есть журнал исполнения, повторы по activity_id, остановка и возобновление. Внешний получатель может иметь свой контракт повторов. [flows_runtime.mdc](../../../.cursor/rules/flows_runtime.mdc) · [purchase_review](../../../apps/flows/bundles/purchase_review/flow.yaml) · [service.py](../../../core/worktracker/service.py)

**Ориентиры.** [Camunda · исправление переменных и повтор](https://docs.camunda.io/docs/components/operate/userguide/resolve-incidents-update-variables/) · [Camunda · массовые повторы или отмена](https://docs.camunda.io/docs/8.8/components/operate/userguide/selections-operations/)

Нужен путь сверки неоднозначного результата, исправления причины и продолжения с правами оператора. Массовые повторы вводить позже.

**Как проверить.** Учётная система приняла заказ, ответ потерян. Найти исходный заказ по ключу и довести процесс до конца без второго заказа.

<a id="A09"></a>
### A09 · Сравнение реального и нормативного процесса

**Не найдено** · По спросу

**Linnex.** События исполнения и статусы дают исходные данные. [flows_runtime.mdc](../../../.cursor/rules/flows_runtime.mdc) · [events.mdc](../../../.cursor/rules/events.mdc) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [UiPath · соответствие модели процесса](https://docs.uipath.com/process-mining/automation-suite/2024.10/user-guide/conformance-checking)

Не нашёл представления фактических маршрутов разных систем с отклонениями от нормативного процесса и временем ожидания.

**Как проверить.** Загрузить журнал по заявкам. Найти обход согласования, возвраты и вклад каждого этапа в задержку.

<a id="A10"></a>
### A10 · Повторяемая установка отраслевого решения

**Частично** · Затем

**Linnex.** Устанавливаются связанные агенты, навыки и MCP. В NetWorkle создаётся пространство из шаблона. [flows.mdc](../../../.cursor/rules/flows.mdc) · [agent_skills.mdc](../../../.cursor/rules/agent_skills.mdc) · [mcp.mdc](../../../.cursor/rules/mcp.mdc) · [networkle.mdc](../../../.cursor/rules/networkle.mdc)

**Ориентиры.** [ELMA365 · экспорт зависимого решения](https://2025-10.help.elma365.com/platform/export-solution-file.html) · [Dify · правила допуска расширений](https://docs.dify.ai/en/develop-plugin/publishing/standards/contributor-covenant-code-of-conduct)

Не подтверждена единая установка комплекта с очередями, ролями, полями, тестами и управляемым обновлением настроек клиента.

**Как проверить.** В новой компании развернуть поддержку, обновить шаблон и сохранить изменённую клиентом очередь и её владельца.

<a id="A11"></a>
### A11 · Автоматическое создание проверок

**Частично** · Затем

**Linnex.** Есть tester, judge, импорт, запись кейса из наблюдения. Пример source_regression готовит CSV на двух редакциях и двух запросах. [source_regression](../../../apps/flows/bundles/source_regression/flow.yaml) · [lab_service.py#L672](../../../apps/flows/src/evaluation/lab_service.py#L672) · [flows.mdc](../../../.cursor/rules/flows.mdc)

**Ориентиры.** [Agentforce · генерация тестов из действий и знаний](https://help.salesforce.com/s/articleView?id=005228642&language=en_US&type=1)

Отдельная задача — предложить набор проверок из знаний и действий самого агента, отметить непокрытые действия и дать эксперту принять примеры.

**Как проверить.** Из регламента и списка действий предложить позитивные и запретительные кейсы. Отбраковать нерелевантные до фиксации эталона.


<a id="group-2"></a>
## Доступ, контроль данных и эксплуатация

<a id="B01"></a>
### B01 · Корпоративный вход и увольнение

**Не найдено** · Сейчас

**Linnex.** Есть приглашения, пользователи, членство и OpenFGA. OIDC в проверенном адаптере относится к подтверждению телефона. [authorization.mdc](../../../.cursor/rules/authorization.mdc) · [invites.mdc](../../../.cursor/rules/invites.mdc) · [oauth_id.py](../../../core/clients/phone_verification/oauth_id.py)

**Ориентиры.** [Яндекс 360 · федерация входа](https://www.yandex.ru/support/yandex-360/business/admin/ru/sso/setup) · [Яндекс 360 · синхронизация Active Directory](https://yandex.ru/support/yandex-360/business/admin/ru/sso/scim/scim-windows/scim-setup)

Не нашёл подключения корпоративного провайдера клиента с управлением группами и SCIM. Начать с одного каталога пилота и отзыва доступа.

**Как проверить.** Удалить сотрудника из тестовой группы в каталоге. Измерить отзыв активных сеансов, личных подключений и прав, передать владение агентом.

<a id="B02"></a>
### B02 · Обязательный второй фактор

**Не найдено** · Затем

**Linnex.** Поддерживаются внешние способы входа. Внешний провайдер может сам запрашивать второй фактор. [authorization.mdc](../../../.cursor/rules/authorization.mdc) · [oauth_id.py](../../../core/clients/phone_verification/oauth_id.py) · [mobile.mdc](../../../.cursor/rules/mobile.mdc)

**Ориентиры.** [Яндекс 360 · второй фактор домена](https://www.yandex.ru/support/yandex-360/business/admin/ru/security/security-recommendations)

Не нашёл задаваемого компанией требования ко всем путям входа администраторов и отчёта об исключениях.

**Как проверить.** Обязать администраторов использовать второй фактор, проверить альтернативный вход и процедуру восстановления.

<a id="B03"></a>
### B03 · Куда агент может отправить данные

**Частично** · Сейчас

**Linnex.** Есть разграничение доступа, выдача полномочий, подтверждение вызова, ограничения HTTP и каталог MCP. [tool_approval.py#L37](../../../apps/flows/src/services/tool_approval.py#L37) · [tool_contracts.py#L59](../../../apps/flows/src/models/tool_contracts.py#L59) · [mcp.mdc](../../../.cursor/rules/mcp.mdc) · [eval.mdc](../../../.cursor/rules/eval.mdc) · [scopes.mdc](../../../.cursor/rules/scopes.mdc)

**Ориентиры.** [Copilot Studio · запрет каналов, HTTP и коннекторов](https://learn.microsoft.com/en-us/microsoft-copilot-studio/admin-data-loss-prevention) · [AWS AgentCore · правила вызовов инструментов](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-core-concepts.html) · [AWS AgentCore · условия на аргументы](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-conditions.html)

Не подтверждено общее правило компании для сочетания источника, назначения и канала. Право читать документ и право отправлять письмо по отдельности недостаточны.

**Как проверить.** Разрешить чтение договора и письмо коллеге. Запретить тот же фрагмент во внешнем канале, указать правило и зарегистрировать решение.

<a id="B04"></a>
### B04 · Маскирование чувствительных фрагментов

**Не найдено** · Затем

**Linnex.** Есть изоляция компаний и отдельных секретов. Ограничение полей в конкретных ответах отличается от анализа свободного текста. [scopes.mdc](../../../.cursor/rules/scopes.mdc) · [tracing.mdc](../../../.cursor/rules/tracing.mdc) · [ai_models.mdc](../../../.cursor/rules/ai_models.mdc)

**Ориентиры.** [Amazon Bedrock · блокировка и обезличивание](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-sensitive-filters.html)

Не нашёл настраиваемого фильтра на пути к модели, в ответе и выгрузке трассы. Проверять русский корпус отдельно.

**Как проверить.** На синтетических примерах сравнить пропуски и ложные блокировки по типу данных. Проверить журналы и вложения.

<a id="B05"></a>
### B05 · Реестр агентов для администратора

**Частично** · Затем

**Linnex.** Есть владельцы, версии, сотрудники, каталоги навыков и установленных серверов. [flows.mdc](../../../.cursor/rules/flows.mdc) · [flow_employee.mdc](../../../.cursor/rules/flow_employee.mdc) · [mcp.mdc](../../../.cursor/rules/mcp.mdc) · [billing.mdc](../../../.cursor/rules/billing.mdc)

**Ориентиры.** [Copilot Studio Agent Kit · инвентаризация](https://learn.microsoft.com/microsoft-copilot-studio/guidance/kit-agent-inventory)

Нужна единая выборка по компании с внешними каналами, доступом, расходами, активностью, исключениями и передачей владения.

**Как проверить.** Показать действующих агентов уволенного владельца с внешней записью. Остановить один, передать другому владельцу и проверить результат.

<a id="B06"></a>
### B06 · Бюджет одного агента

**Частично** · Сейчас

**Linnex.** Есть расчёт расходов, лимит компании и max_cost в контракте выдачи полномочий. [service.py#L247](../../../core/billing/service.py#L247) · [tool_contracts.py#L59](../../../apps/flows/src/models/tool_contracts.py#L59) · [billing.mdc](../../../.cursor/rules/billing.mdc)

**Ориентиры.** [Copilot Studio · месячный лимит агента](https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/govern-credit-consumption)

Не подтвердил самостоятельную месячную квоту конкретного агента с поведением при конкурирующих запусках. Нужны предупреждение и безопасная остановка.

**Как проверить.** Запустить одновременно две дорогие задачи. Показать зарезервированную и итоговую сумму, не заблокировать соседнюю очередь.

<a id="B07"></a>
### B07 · История критичных действий

**Частично** · Сейчас

**Linnex.** В разных местах есть события, технические трассы, подтверждения с привязкой к аргументам и учёт расхода. [tool_approval.py#L37](../../../apps/flows/src/services/tool_approval.py#L37) · [tracing.mdc](../../../.cursor/rules/tracing.mdc) · [events.mdc](../../../.cursor/rules/events.mdc) · [flows_runtime.mdc](../../../.cursor/rules/flows_runtime.mdc)

**Ориентиры.** [Power Platform · журнал действий](https://learn.microsoft.com/en-us/power-platform/admin/activity-logging-auditing/activity-logs-overview)

Не подтверждена единая доступная клиенту история выдачи прав, публикаций и внешних действий с выгрузкой для расследования.

**Как проверить.** От номера операции вывести субъекта, делегирование, версию, разрешившее правило, подтверждение и квитанцию получателя без содержимого секрета.

<a id="B08"></a>
### B08 · Удержание данных для расследования

**Не найдено** · По спросу

**Linnex.** Есть история, версии и технические сроки хранения отдельных подсистем. [sync.mdc](../../../.cursor/rules/sync.mdc) · [files.mdc](../../../.cursor/rules/files.mdc) · [infrastructure.mdc](../../../.cursor/rules/infrastructure.mdc)

**Ориентиры.** [Microsoft Teams · правила хранения](https://learn.microsoft.com/en-us/purview/retention-policies-teams?view=o365-worldwide) · [Microsoft Purview · удержание данных по делу](https://learn.microsoft.com/en-us/purview/edisc-hold-manage)

Не нашёл политики хранения по подразделению с временным запретом уничтожения по делу и контролируемой выгрузкой сообщений.

**Как проверить.** Снять копию тестового дела, проверить сохранность удалённого сообщения на время удержания и дальнейшее применение политики.

<a id="B09"></a>
### B09 · Восстановление рабочей компании

**Проверить** · Сейчас

**Linnex.** Имеются скрипты резервного копирования и восстановления PostgreSQL. Вложения и права затрагивают другие хранилища. [backup-postgres.sh](../../../deploy/scripts/backup-postgres.sh) · [restore-postgres.sh](../../../deploy/scripts/restore-postgres.sh) · [files-platform-audit.md#L145](../../../docs/research/files-platform-audit.md#L145) · [authorization.mdc](../../../.cursor/rules/authorization.mdc)

**Ориентиры.** [Power Platform · восстановление среды](https://learn.microsoft.com/en-us/power-platform/admin/backup-restore-environments)

Время восстановления, допустимая потеря данных и согласованность после аварии не подтверждены практическим испытанием в рамках исследования.

**Как проверить.** На изолированном стенде восстановить компанию на контрольную точку. Сверить документы, связи, права, очередь и незавершённые действия.

<a id="B10"></a>
### B10 · Отказ площадки и частная установка

**Граница** · По спросу

**Linnex.** В правиле эксплуатации описана одноузловая конфигурация. Есть Helm и средства наблюдения. [infrastructure.mdc](../../../.cursor/rules/infrastructure.mdc)

**Ориентиры.** [ELMA365 · отказоустойчивая установка](https://www.help.elma365.com/platform/fail-safe-kubernetes-cluster.html)

Из этой конфигурации нельзя вывести устойчивость к потере узла или готовность тиражировать изолированную инсталляцию. Текущий кластер не обследовался.

**Как проверить.** Для клиента с таким требованием провести отказ узла на стенде, обновление и откат с сохранением доступности и данных.

<a id="B11"></a>
### B11 · Использование и эффект по командам

**Частично** · Затем

**Linnex.** Расходы известны по операциям. Результаты работы и оценки хранятся отдельно. [billing.mdc](../../../.cursor/rules/billing.mdc) · [lab_service.py#L672](../../../apps/flows/src/evaluation/lab_service.py#L672) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [ChatGPT Enterprise · аналитика использования](https://help.openai.com/en/articles/10875114-workspace-analytics-for-chatgpt-enterprise-and-edu)

Нужна воронка от первого успешного результата до повторного использования, срез по командам и связь со стоимостью принятого результата.

**Как проверить.** Разделить пользователей, запустивших агента, получивших результат и вернувшихся через неделю. Показать переделки и стоимость.


<a id="group-3"></a>
## Знания, память, документы и аналитика

<a id="C01"></a>
### C01 · Поиск и память по нескольким источникам

**Есть** · Сохранить

**Linnex.** Гибридный поиск, повторное ранжирование, граф связей, сохраняемые наблюдения и публикуемые версии банков знаний. Внешний agentset имеет ограничения по свежести и лексике. [networkle.mdc](../../../.cursor/rules/networkle.mdc) · [rag.mdc](../../../.cursor/rules/rag.mdc) · [flows.mdc](../../../.cursor/rules/flows.mdc) · [search.mdc](../../../.cursor/rules/search.mdc)

**Ориентиры.** [ChatGPT · источники, ссылки и права](https://help.openai.com/en/articles/12628342-company-knowledge-in-chatgpt) · [Gemini Enterprise · коннекторы и синхронизация](https://docs.cloud.google.com/gemini/enterprise/docs/connectors/introduction-to-connectors-and-data-stores)

Защищать преимущество на вопросах, где нужно сопоставить карточку, заметку и документ. Сравнимость по скорости и точности неизвестна.

**Как проверить.** Один набор сложных вопросов проверить с графом и без, измерить правильность, полноту источников, задержку и стоимость.

<a id="C02"></a>
### C02 · Отзыв доступа после индексации

**Проверить** · Сейчас

**Linnex.** Для Wiki предусмотрен отдельный закрытый индекс, для Office — индекс каталога, для NetWorkle — память. Есть проверки прав. В файловом аудите оставлена сквозная проверка. [files-platform-audit.md#L145](../../../docs/research/files-platform-audit.md#L145) · [wiki.mdc](../../../.cursor/rules/wiki.mdc) · [office.mdc](../../../.cursor/rules/office.mdc) · [rag.mdc](../../../.cursor/rules/rag.mdc) · [networkle.mdc](../../../.cursor/rules/networkle.mdc)

**Ориентиры.** [ChatGPT · источники, ссылки и права](https://help.openai.com/en/articles/12628342-company-knowledge-in-chatgpt) · [Microsoft 365 · ограничения обновления прав при обходе](https://learn.microsoft.com/microsoft-365/copilot/connectors/frequently-asked-questions)

Доказать прекращение выдачи из производных представлений и повторных запросов. Эта строка не утверждает, что данные утекают.

**Как проверить.** После отзыва у двух пользователей проверить новый запрос, старый диалог, извлечение по памяти, цитату, экспорт и запрос от имени агента.

<a id="C03"></a>
### C03 · Корпоративные источники с правами

**Частично** · Затем

**Linnex.** Есть подключения к Google Docs и Sheets, собственным базам, почте и каталогам документов. [integrations.mdc](../../../.cursor/rules/integrations.mdc) · [catalog.py#L40](../../../core/datasources/catalog.py#L40) · [mail.mdc](../../../.cursor/rules/mail.mdc) · [rag.mdc](../../../.cursor/rules/rag.mdc)

**Ориентиры.** [Gemini Enterprise · коннекторы и синхронизация](https://docs.cloud.google.com/gemini/enterprise/docs/connectors/introduction-to-connectors-and-data-stores) · [Microsoft 365 · ограничения обновления прав при обходе](https://learn.microsoft.com/microsoft-365/copilot/connectors/frequently-asked-questions)

Не подтверждён готовый импорт внешнего хранилища со списками доступа на каждый объект, обработкой перемещения и удаления, диагностикой отставания.

**Как проверить.** На одном внешнем источнике изменить только права, затем переместить и удалить файл. Увидеть задержку и причину рассинхронизации.

<a id="C04"></a>
### C04 · Ответ по действующей редакции

**Граница** · Сейчас

**Linnex.** Шаблон policy_reader ищет фразу в Word или PDF и показывает до трёх совпадений. Платформа отдельно поддерживает семантический поиск. [policy_reader](../../../apps/flows/bundles/policy_reader/flow.yaml) · [source_regression](../../../apps/flows/bundles/source_regression/flow.yaml) · [rag.mdc](../../../.cursor/rules/rag.mdc)

**Ориентиры.** [ChatGPT · источники, ссылки и права](https://help.openai.com/en/articles/12628342-company-knowledge-in-chatgpt) · [Notion · подтверждение страниц со сроком](https://www.notion.com/help/wikis-and-verified-pages)

Узкий шаблон не решает задачу ответа по смыслу на основе нескольких редакций. Нужны дата действия, точная опора и возможность воздержаться.

**Как проверить.** Дать два противоречащих регламента и перефразированный вопрос. Открыть нужный фрагмент правильной версии или явно зафиксировать конфликт.

<a id="C05"></a>
### C05 · Ответственный за актуальность Wiki

**Частично** · Затем

**Linnex.** Есть дерево, история, публикации, права и комментарии. [wiki.mdc](../../../.cursor/rules/wiki.mdc) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [Notion · подтверждение страниц со сроком](https://www.notion.com/help/wikis-and-verified-pages) · [Confluence · массовая работа с контентом](https://support.atlassian.com/confluence-cloud/docs/manage-your-content-tree/)

Не нашёл срока подтверждения страницы владельцем и управления устаревшими материалами сразу для поиска и агентов.

**Как проверить.** По истечении срока редактор получает задачу, а статус источника в ответах меняется. Закрытие задачи привязано к версии.

<a id="C06"></a>
### C06 · Исправление долговременной памяти

**Проверить** · Затем

**Linnex.** Есть заметки, консолидация, recall и отзыв выпуска. Удаление исходной заметки и отмена выведенного факта требуют отдельного испытания. [networkle.mdc](../../../.cursor/rules/networkle.mdc) · [flows.mdc](../../../.cursor/rules/flows.mdc) · [scopes.mdc](../../../.cursor/rules/scopes.mdc)

**Ориентиры.** [ChatGPT · просмотр и удаление памяти](https://help.openai.com/en/articles/8590148-memory-in-chatgpt)

Нужен понятный ответ, что запомнено, на чём основано и где исправление уже применилось. Отделить историю от вновь извлекаемых знаний.

**Как проверить.** Заменить неверное условие договора. Проверить следующий ответ, выводы графа, повторное извлечение и объяснение источника.

<a id="C07"></a>
### C07 · Согласование именно этой версии файла

**Частично** · Затем

**Linnex.** Есть совместный редактор, файл, задачи согласования закупки и защита от старой версии в шаблоне. [office.mdc](../../../.cursor/rules/office.mdc) · [files.mdc](../../../.cursor/rules/files.mdc) · [purchase_review](../../../apps/flows/bundles/purchase_review/flow.yaml)

**Ориентиры.** [Google Drive · согласование и блокировка файла](https://support.google.com/drive/answer/9387535?co=GENIE.Platform%3DDesktop&hl=en) · [Directum RX · договорной процесс](https://www.directum.ru/solution/rx_contract_management)

Не подтверждён общий маршрут из карточки Office с фиксированной редакцией, подписями согласующих и повторным запуском при изменении содержимого.

**Как проверить.** Второй автор меняет сумму после первого согласования. Старое решение остаётся на предыдущей версии и не даёт выполнить новую.

<a id="C08"></a>
### C08 · Внешнее подписание и ЭДО в РФ

**Не найдено** · Затем

**Linnex.** Файл и внутреннее согласование существуют. Шаблон закупки явно завершает работу протоколом. [purchase_review](../../../apps/flows/bundles/purchase_review/flow.yaml) · [office.mdc](../../../.cursor/rules/office.mdc) · [integrations.mdc](../../../.cursor/rules/integrations.mdc)

**Ориентиры.** [Directum · обмен и подпись с контрагентом](https://www.directum.ru/solution/rx_extra_document_management) · [Диадок · статусы документов в модуле 1С](https://support.kontur.ru/diadoc-1c7x/41847-poluchenie_dokumentov_i_statusy)

Не нашёл готовой интеграции с оператором ЭДО, контролем полномочий подписанта, статусами контрагента и возвратом подписанного комплекта.

**Как проверить.** Через тестовый контур одного оператора пройти отправку, отказ, исправление и получение документов. Повтор статуса не создаёт дубль.

<a id="C09"></a>
### C09 · Проверка первичных документов

**Граница** · По спросу

**Linnex.** Есть извлечение из файлов и сверка таблиц. invoice_reconciliation ограничивает реестр тысячей записей и 256 КБ и не меняет проводки. [invoice_reconciliation](../../../apps/flows/bundles/invoice_reconciliation/flow.yaml) · [files-platform-audit.md#L145](../../../docs/research/files-platform-audit.md#L145) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [Directum · кейс обработки первичных документов](https://www.directum.ru/clients/projects/sds_azot_directum) · [Directum · входящие первичные документы](https://www.directum.ru/blog-post/directum_predstavljaet_reshenie_dlja_intellektualnojj_obrabotki_vkhodjashhikh_pervichnykh_dokumentov) · [Directum · обмен и подпись с контрагентом](https://www.directum.ru/solution/rx_extra_document_management)

Для бухгалтерии нужна очередь сомнительных полей со ссылкой на место в оригинале и подтверждённая передача результата в учётную систему.

**Как проверить.** Прогнать скан и кредитовое исправление, проверить реквизиты и расхождения. Оператор подтверждает только спорные поля.

<a id="C10"></a>
### C10 · Постоянная управленческая отчётность

**Граница** · Затем

**Linnex.** director_report строит файлы и график по 14 дням с тремя полями. Существуют SQL-источники, таблицы, код и расписание. [director_report](../../../apps/flows/bundles/director_report/flow.yaml) · [catalog.py#L40](../../../core/datasources/catalog.py#L40) · [datasources.mdc](../../../.cursor/rules/datasources.mdc) · [office.mdc](../../../.cursor/rules/office.mdc)

**Ориентиры.** [DataLens · разграничение строк данных](https://yandex.cloud/ru/docs/datalens/security/row-level-security) · [Power BI · цели и история показателей](https://learn.microsoft.com/power-bi/create-reports/service-goals-introduction)

Нет подтверждения общей версии показателя, прав на строки аналитического набора, истории целей и расшифровки до операций в этом продукте.

**Как проверить.** Двум филиалам показать общий отчёт со своими строками. От выручки перейти к заказам и увидеть время последнего обновления.


<a id="group-4"></a>
## NetWorkle, поддержка и продажи

<a id="D01"></a>
### D01 · Автоматизация по стадии сделки

**Частично** · Затем

**Linnex.** Есть этапы, сумма, вероятность, срок, события NetWorkle, доски задач и коннектор amoCRM. [system_templates.py#L1391](../../../apps/networkle/system_templates.py#L1391) · [networkle.mdc](../../../.cursor/rules/networkle.mdc) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc) · [integrations](../../../apps/networkle/integrations)

**Ориентиры.** [amoCRM · триггеры при смене этапа](https://www.amocrm.ru/support/starting_work/digital_pipeline) · [Битрикс24 · свои стадии и роботы](https://helpdesk.bitrix24.ru/open/18913884)

Не нашёл готового рабочего места настройки правил на стадии сделки, обязательных данных при переходе и воронки с историей переходов. Сборка через Flows возможна.

**Как проверить.** Владелец продаж без кода задаёт обязательный реквизит при переходе и напоминание через два дня. Повтор события не дублирует задачу.

<a id="D02"></a>
### D02 · Прогноз продаж и изменения за неделю

**Не найдено** · По спросу

**Linnex.** Данные сделки и подготовка справки к переговорам есть. [system_templates.py#L1391](../../../apps/networkle/system_templates.py#L1391) · [deal_brief](../../../apps/flows/bundles/deal_brief/flow.yaml) · [api](../../../apps/networkle/api)

**Ориентиры.** [Salesforce · изменения сроков и сумм](https://help.salesforce.com/s/articleView?id=sales.pipeline_inspection_managing_pipelines_overview.htm&language=en_US&type=5) · [Salesforce · сделки внутри прогноза](https://help.salesforce.com/s/articleView?id=sf.forecasts3_opportunity_detail.htm&language=en_US&release=244.8.0&type=5)

Не найден обзор, объясняющий сдвиг прогноза за период через переносы, выигранные и потерянные суммы, смену стадии и категории.

**Как проверить.** Сопоставить две недели, раскрыть изменение суммы до карточек и сверить итоги с журналом событий по валютам.

<a id="D03"></a>
### D03 · Окупаемость рекламы

**Не найдено** · По спросу

**Linnex.** Есть настраиваемые сущности и отчёты по входным данным. [api](../../../apps/networkle/api) · [director_report](../../../apps/flows/bundles/director_report/flow.yaml)

**Ориентиры.** [Битрикс24 · окупаемость каналов](https://helpdesk.bitrix24.ru/open/8961193/)

Нет подтверждения встроенного пути от затрат канала и касания до оплаченной сделки, возврата и атрибуции.

**Как проверить.** Загрузить расходы двух каналов и одну продажу с двумя касаниями. Показать правило распределения и эффект возврата.

<a id="D04"></a>
### D04 · От сделки к счёту и оплате

**Частично** · По спросу

**Linnex.** Есть реквизиты сделки, генерация файлов, письмо и сверка платежей из реестров. [system_templates.py#L1391](../../../apps/networkle/system_templates.py#L1391) · [mail.mdc](../../../.cursor/rules/mail.mdc) · [invoice_reconciliation](../../../apps/flows/bundles/invoice_reconciliation/flow.yaml)

**Ориентиры.** [Битрикс24 · выставление и отправка счёта](https://helpdesk.bitrix24.ru/open/27705182/) · [1С · обмен данными с интернет-магазином](https://v8.1c.ru/tekhnologii/obmen-dannymi-i-integratsiya/realizovannye-resheniya/obmen-dannymi-s-internet-magazinom/)

Не подтверждена единая операция выставления счёта из NetWorkle с номером в учётной системе, доставкой и частичным погашением.

**Как проверить.** Из сделки выпустить счёт, принять два частичных платежа и повтор сообщения, пересчитать задолженность без ручного переноса.

<a id="D05"></a>
### D05 · Соглашения об уровне обслуживания

**Частично** · Сейчас

**Linnex.** У NetWorkle-тикета есть sla_minutes, у WorkItem — срок, состояния и очередь. У оператора есть ответ или перехват разговора. [system_templates.py#L3037](../../../apps/networkle/system_templates.py#L3037) · [work_item.py](../../../core/worktracker/models/work_item.py) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc) · [work_queues.py](../../../apps/worktracker/api/work_queues.py)

**Ориентиры.** [Яндекс Трекер · правила для очереди](https://yandex.ru/support/tracker/ru/sla-head?lang=ru-RU) · [Яндекс Трекер · расписание, пауза и предупреждение](https://www.yandex.ru/support/tracker/ru/manager/sla)

Не нашёл расчёта раздельных таймеров реакции и решения по рабочему календарю с паузой и предупреждением. Поле в тикете этого не обеспечивает.

**Как проверить.** Письмо в конце пятницы, смена очереди, ожидание клиента, праздник, повторное открытие. Показать минуты и историю каждой паузы.

<a id="D06"></a>
### D06 · Распределение обращений

**Частично** · Затем

**Linnex.** Оператор может взять задачу. В return_support перевод к старшему задаётся порогом в 5 000 ₽ внутри сценария. [return_support](../../../apps/flows/bundles/return_support/flow.yaml) · [work_queues.py](../../../apps/worktracker/api/work_queues.py) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [Битрикс24 · способы распределения диалогов](https://helpdesk.bitrix24.ru/open/26228062/) · [Битрикс24 · нагрузка по каналам](https://helpdesk.bitrix24.ru/open/25904116/)

Не найден настраиваемый диспетчер по смене, навыку, доступности, лимиту параллельных диалогов и времени до нарушения.

**Как проверить.** При двух занятых сотрудниках и одном свободном отдать обращение доступному специалисту, объяснить выбор и перевести при просрочке.

<a id="D07"></a>
### D07 · Единая история клиента по каналам

**Частично** · Затем

**Linnex.** Есть Telegram, почта, веб-виджет, очередь и граф NetWorkle. Есть отдельные правила идентичности и сессий. [enums.py#L105](../../../apps/flows/src/models/enums.py#L105) · [networkle.mdc](../../../.cursor/rules/networkle.mdc) · [customers.mdc](../../../.cursor/rules/customers.mdc) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [Битрикс24 · чат-трекер клиента](https://helpdesk.bitrix24.ru/open/26569982/) · [Битрикс24 · обработка разных каналов](https://helpdesk.bitrix24.ru/open/27516124/)

Не подтверждено безопасное объединение клиента между каналами с маршрутизацией истории и возможностью отменить неверную связь.

**Как проверить.** Обращения из письма и чата объединить после подтверждения личности. Общий телефон двух людей не должен раскрыть историю.

<a id="D08"></a>
### D08 · Почему агент не решил вопрос

**Не найдено** · Затем

**Linnex.** Лаборатория оценивает ответ и умеет сохранять наблюдение как тест. Есть передача оператору. [lab_service.py#L672](../../../apps/flows/src/evaluation/lab_service.py#L672) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc) · [wiki.mdc](../../../.cursor/rules/wiki.mdc)

**Ориентиры.** [Intercom Fin · рекомендации для базы знаний](https://www.intercom.com/help/en/articles/11390088-optimize-fin-instantly-with-the-help-of-ai) · [Intercom Fin · разбор причин эскалации](https://www.intercom.com/help/en/articles/15599377-update-to-fin-performance-metrics)

Не нашёл обзора по причинам неполного решения и очереди рекомендаций редактору знаний с повторной измеримой проверкой после правки.

**Как проверить.** Сгруппировать 20 нерешённых обращений, выявить пробел, обновить статью, повторить тесты и сравнить повторные обращения.

<a id="D09"></a>
### D09 · Публикация бота в MAX

**Граница** · По спросу

**Linnex.** В перечислении TriggerType пять вариантов. Для Telegram есть специализированный путь. Для MAX такого типа нет. [enums.py#L105](../../../apps/flows/src/models/enums.py#L105) · [triggers_runtime_matrix.md](../../../apps/flows/docs/triggers_runtime_matrix.md)

**Ориентиры.** [Yandex AI Studio · каналы публикации агентов](https://yandex.cloud/ru/blog/digest-november-2026)

Через вебхук можно реализовать адаптер. Штатное подключение MAX с настройкой канала и доставкой ответов не подтверждено.

**Как проверить.** Подключить тестовый бот без кода, пройти диалог с вложением, подключением оператора и повтором сообщения.

<a id="D10"></a>
### D10 · Телефонные кампании

**Не найдено** · По спросу

**Linnex.** Есть голосовые сессии, распознавание, синтез, запись встреч и телефония подтверждения номера. [voice.mdc](../../../.cursor/rules/voice.mdc) · [sync.mdc](../../../.cursor/rules/sync.mdc) · [customers.mdc](../../../.cursor/rules/customers.mdc)

**Ориентиры.** [Just AI · настройка обзвона](https://help.cloud.just-ai.com/aimylogic/smart_calls/new_smart_call/) · [Just AI · отчёт о попытках](https://help.cloud.just-ai.com/aimylogic/smart_calls/calls_api/campaign_reports/)

Не нашёл управления кампаниями исходящих звонков с расписанием, попытками и отчётом по результатам. Нужен партнёр для телефонной сети.

**Как проверить.** На закрытом наборе тестовых номеров различить отказ, занятость и отсутствие ответа. Прекращать повторы по правилам кампании.

<a id="D11"></a>
### D11 · Фактическое решение возврата

**Граница** · Сейчас

**Linnex.** return_support читает внутреннюю задачу автора и передаёт вопрос сотруднику. Сумма вводится пользователем. Деньги не перечисляются. [return_support](../../../apps/flows/bundles/return_support/flow.yaml) · [order_service.py#L362](../../../apps/shop/services/order_service.py#L362)

**Ориентиры.** [Shopify · заявки покупателя на возврат](https://help.shopify.com/en/manual/fulfillment/managing-orders/returns/self-serve-returns/index) · [ЮKassa · полный и частичный возврат](https://yookassa.ru/developers/payment-acceptance/after-the-payment/refunds)

В качестве пилота сервисной команды годится статус и разбор. Финансовое решение требует основания в платеже, лимитов и квитанции.

**Как проверить.** На первом этапе закрыть обращение со ссылкой на подтверждение оператора. Позже сверять сумму с оплатой и фактическим возвратом.


<a id="group-5"></a>
## Совместная работа, клиенты и интеграции

<a id="E01"></a>
### E01 · Из встречи в поручения

**Граница** · Затем

**Linnex.** Sync записывает звонок и собирает расшифровку. Вход meeting_actions требует дату, ссылку и до 20 строк по 180 символов. Вопросы определяются по знаку в конце. [sync.mdc](../../../.cursor/rules/sync.mdc) · [meeting_actions](../../../apps/flows/bundles/meeting_actions/flow.yaml)

**Ориентиры.** [Телемост · конспект и расшифровка](https://www.yandex.ru/support/yandex-360/business/telemost/web/ru/call/summary) · [Teams · итоги встречи и задачи](https://support.microsoft.com/en-us/teams/meetings/meeting-recap-app-teams)

Не доказан прямой путь от произвольного звонка к подборке поручений с автором, временем фразы и итогом в чате. Подтверждение исполнителя уже есть.

**Как проверить.** В живой записи два одноимённых сотрудника, отказ от поручения и перенос срока. Создать только согласованные задачи, перейти к цитате.

<a id="E02"></a>
### E02 · Закупка с замещением и изменением суммы

**Граница** · По спросу

**Linnex.** purchase_review создаёт две задачи разным сотрудникам, срок фиксирован в два дня, решения сверяются по версии. На выходе Word. [purchase_review](../../../apps/flows/bundles/purchase_review/flow.yaml) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [ELMA365 · монитор и карта экземпляра](https://elma365.com/ru/help/platform/360010403439.html) · [Directum RX · договорной процесс](https://www.directum.ru/solution/rx_contract_management)

Для повторяемого процесса нужны маршрут по сумме и юрлицу, делегирование, замещение отсутствующего, завершение в учётной системе.

**Как проверить.** Изменить сумму после первого решения, заменить отсутствующего руководителя. В учёт уходит только утверждённая редакция.

<a id="E03"></a>
### E03 · Планирование нескольких команд

**Частично** · По спросу

**Linnex.** У WorkItem есть доски, приоритет, родитель, блокировки, исполнители и срок. [work_item.py](../../../core/worktracker/models/work_item.py) · [worktracker.mdc](../../../.cursor/rules/worktracker.mdc)

**Ориентиры.** [Jira Premium · план и загрузка команд](https://support.atlassian.com/jira-software-cloud/docs/what-is-advanced-roadmaps)

Не нашёл общей модели мощности команды, оценок по периодам, сценариев перепланирования и зависимости дат нескольких проектов.

**Как проверить.** Перенести одну зависимость на неделю. До сохранения показать перегрузку двух команд и сдвиг зависимой поставки.

<a id="E04"></a>
### E04 · Совместимость с корпоративной почтой

**Граница** · Затем

**Linnex.** Есть личные и общие ящики, IMAP, SMTP, приглашения и CalDAV. В правиле почты вход в IMAP и SMTP по паролю. [mail.mdc](../../../.cursor/rules/mail.mdc) · [integrations.mdc](../../../.cursor/rules/integrations.mdc)

**Ориентиры.** [Exchange Online · отказ от базового входа IMAP](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online?source=recommendations) · [Outlook · общий ящик и календарь](https://support.microsoft.com/en-us/outlook/sharing/open-and-use-a-shared-mailbox-in-outlook)

Для Exchange Online прямой вход IMAP с базовой аутентификацией неприменим. Нужен поддерживаемый путь OAuth или партнёрский шлюз, если клиент использует этот сервис.

**Как проверить.** Подключить ящик без хранения пароля пользователя, обработать обновление и отзыв полномочий, доказать отсутствие дублей.

<a id="E05"></a>
### E05 · Работа на телефоне и продолжение после потери сети

**Проверить** · Затем

**Linnex.** Есть мобильные профили, уведомления и системная авторизация. Для склада есть отдельная инструкция об отложенной отправке. [mobile.mdc](../../../.cursor/rules/mobile.mdc) · [products.json](../../../mobile/config/products.json) · [linnex-mobile-ux-2026.md#L92](../../../docs/research/linnex-mobile-ux-2026.md#L92) · [README.md](../../../docs/scenarios/stock/tsd-offline-outbox/stock-tsd-offline-outbox/README.md)

**Ориентиры.** [Power Apps · работа при отсутствии связи](https://learn.microsoft.com/en-us/power-apps/mobile/canvas-mobile-offline-working) · [Power Apps · ошибки синхронизации](https://learn.microsoft.com/en-us/troubleshoot/power-platform/power-apps/mobile-apps/mobile-offline-troubleshooting)

Устаревшие замечания из аудита не переносились на новые сборки. Нужны измерения восстановления формы, файла и последнего шага на реальных устройствах.

**Как проверить.** На обеих ОС открыть задачу из уведомления, уйти в фон, потерять сеть и повторить подтверждение. Проверить отсутствие дубля и правильную компанию.

<a id="E06"></a>
### E06 · Управление приложением на личном устройстве

**Не найдено** · По спросу

**Linnex.** Есть разделение компаний и сессий, мобильная оболочка и профили сборки. [mobile.mdc](../../../.cursor/rules/mobile.mdc) · [products.json](../../../mobile/config/products.json) · [scopes.mdc](../../../.cursor/rules/scopes.mdc)

**Ориентиры.** [Intune · выборочное удаление данных](https://learn.microsoft.com/en-us/intune/app-management/protection/wipe-corporate-data) · [Intune · ограничения приложений iOS](https://learn.microsoft.com/en-us/intune/intune-service/apps/app-protection-policy-settings-ios)

Не подтверждена поддержка корпоративного удаления данных одного приложения и ограничений передачи содержимого между приложениями.

**Как проверить.** На управляемом тестовом устройстве отозвать доступ и проверить удаление локальной корпоративной копии с сохранением личных данных.

<a id="E07"></a>
### E07 · Делегирование разработки без открытого ноутбука

**Частично** · По спросу

**Linnex.** Desktop работает с локальной папкой, отдельной рабочей копией, проверкой изменений и PR. Серверная песочница существует отдельно. [desktop.mdc](../../../.cursor/rules/desktop.mdc) · [linnex-desktop-recheck.md](../../../docs/research/linnex-desktop-recheck.md) · [sandbox.mdc](../../../.cursor/rules/sandbox.mdc)

**Ориентиры.** [GitHub Copilot · облачная работа с PR](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/use-cloud-agent-on-github)

Не подтвердил готовый путь от задачи репозитория к изменениям, тестам и PR в автономной облачной среде с продолжением ревью.

**Как проверить.** Закрыть клиент после постановки задачи. Изолированный исполнитель оставляет проверяемый PR и принимает правку отдельным коммитом.

<a id="E08"></a>
### E08 · Управляемая политика локальных инструментов

**Частично** · Затем

**Linnex.** Есть ограничения команд ОС, подтверждения, управление установкой MCP и блокировка переопределений каталога. [desktop.mdc](../../../.cursor/rules/desktop.mdc) · [mcp.mdc](../../../.cursor/rules/mcp.mdc) · [tool_approval.py#L37](../../../apps/flows/src/services/tool_approval.py#L37)

**Ориентиры.** [Claude Code · централизованный запрет MCP для Chrome](https://code.claude.com/docs/en/chrome)

Проверить запрет выбранного расширения для группы сразу на рабочих станциях и при ручной настройке. Ограничение установки и ограничение исполнения различаются.

**Как проверить.** После изменения политики уже установленный запрещённый сервер не вызывается. Пользователь видит причину и разрешённый вариант.

<a id="E09"></a>
### E09 · Качество и поддержка расширений

**Частично** · Затем

**Linnex.** Есть каталог MCP, автоматическая установка одобренных серверов, обновления, навыки и инструменты. [mcp.mdc](../../../.cursor/rules/mcp.mdc) · [agent_skills.mdc](../../../.cursor/rules/agent_skills.mdc) · [tools](../../../apps/flows/tools)

**Ориентиры.** [Dify · правила допуска расширений](https://docs.dify.ai/en/develop-plugin/publishing/standards/contributor-covenant-code-of-conduct) · [Power Platform · сертификация коннектора](https://learn.microsoft.com/en-us/connectors/custom-connectors/submit-for-certification)

Не найден полный цикл для стороннего поставщика с проверкой разрешений, тестом новой версии, поддержкой, отзывом и оповещением клиентов.

**Как проверить.** Обновление просит дополнительное право. Установленная версия продолжает работать до принятия изменений. Отзыв виден владельцам.

<a id="E10"></a>
### E10 · Поддерживаемый обмен с 1С

**Не найдено** · Затем

**Linnex.** Есть HTTP, MCP, SQL, OAuth, события и импорт amoCRM. В проверенном коде не нашёл готового двустороннего бизнес-обмена с 1С. [integrations.mdc](../../../.cursor/rules/integrations.mdc) · [integrations](../../../apps/networkle/integrations) · [catalog.py#L40](../../../core/datasources/catalog.py#L40) · [catalog.mdc](../../../.cursor/rules/catalog.mdc)

**Ориентиры.** [1С · обмен данными с интернет-магазином](https://v8.1c.ru/tekhnologii/obmen-dannymi-i-integratsiya/realizovannye-resheniya/obmen-dannymi-s-internet-magazinom/) · [МойСклад · обмен с Ozon](https://support.moysklad.ru/hc/ru/%D0%BE%D0%BD%D0%BB%D0%B0%D0%B8%D0%BD%20%D1%82%D0%BE%D1%80%D0%B3%D0%BE%D0%B2%D0%BB%D1%8F/%D0%BC%D0%B0%D1%80%D0%BA%D0%B5%D1%82%D0%BF%D0%BB%D0%B5%D0%B8%D1%81%D1%8B/ozon)

Для РФ важна одна названная конфигурация, направление обмена, стабильные ключи и диагностика конфликтов. Открытый протокол торговли покрывает лишь часть задач.

**Как проверить.** На копии одной базы синхронизировать справочник и статус заказа, повторить пакет и показать журнал несопоставленных объектов.


<a id="group-6"></a>
## Торговля, склад и доставка

<a id="F01"></a>
### F01 · Оплаченный заказ

**Граница** · По спросу

**Linnex.** Витрина, модификаторы, промоакции, программа лояльности, проверка зоны и заказ с ключом повтора уже есть. Заказ является заявкой без оплаты. [shop.mdc](../../../.cursor/rules/shop.mdc) · [order_service.py#L362](../../../apps/shop/services/order_service.py#L362) · [billing.mdc](../../../.cursor/rules/billing.mdc)

**Ориентиры.** [ЮKassa · состояния платежа](https://yookassa.ru/developers/payment-acceptance/getting-started/payment-process) · [ЮKassa · уведомления об операциях](https://yookassa.ru/developers/using-api/webhooks)

Оплата подписки Linnex не закрывает оплату покупателя продавцу. Требуются состояние платежа, проверка статуса, сверка и возврат.

**Как проверить.** В тестовом магазине обработать успешную оплату, отмену, запоздалое уведомление и его повтор. Итог заказа сопоставим с операцией провайдера.

<a id="F02"></a>
### F02 · Продажа последней единицы

**Частично** · По спросу

**Linnex.** У витрины и склада общий товар. У склада есть резервы, у заказа есть события. В проверенном пути оформления не нашёл обязательного подтверждения резерва. [catalog.mdc](../../../.cursor/rules/catalog.mdc) · [order_service.py#L546](../../../apps/shop/services/order_service.py#L546) · [stock.mdc](../../../.cursor/rules/stock.mdc) · [warehouse_service.py](../../../apps/stock/services/warehouse_service.py)

**Ориентиры.** [Shopify · доступный и заказанный остаток](https://help.shopify.com/en/manual/inventory-and-locations/fundamentals/inventory-states) · [Shopify · правила выбора места исполнения](https://help.shopify.com/en/manual/fulfillment/setup/order-routing/understanding-order-routing)

Нужны доступное к обещанию количество, срок резерва, освобождение при отмене и согласование с оплатой. Применять только к учитываемым позициям.

**Как проверить.** Два одновременных заказа на один остаток. Только один получает обещание поставки. После отмены остаток снова доступен.

<a id="F03"></a>
### F03 · Возврат товара и денег

**Частично** · По спросу

**Linnex.** Покупатель может отменить заказ в предусмотренных состояниях. Отдельно есть возврат награды лояльности и обращение сотруднику. [order_service.py#L788](../../../apps/shop/services/order_service.py#L788) · [return_support](../../../apps/flows/bundles/return_support/flow.yaml) · [stock.mdc](../../../.cursor/rules/stock.mdc)

**Ориентиры.** [Shopify · заявки покупателя на возврат](https://help.shopify.com/en/manual/fulfillment/managing-orders/returns/self-serve-returns/index) · [ЮKassa · полный и частичный возврат](https://yookassa.ru/developers/payment-acceptance/after-the-payment/refunds)

Не нашёл связанного возврата части заказа со статусами приёмки, разделением брака и годного товара, частичной выплатой.

**Как проверить.** Из двух позиций вернуть одну. Изменить склад ровно один раз, проверить сумму и связать квитанцию с исходной оплатой.

<a id="F04"></a>
### F04 · Маркетплейсы

**Не найдено** · По спросу

**Linnex.** Есть товарный каталог, своя витрина и управление остатками. [catalog.mdc](../../../.cursor/rules/catalog.mdc) · [shop.mdc](../../../.cursor/rules/shop.mdc) · [stock.mdc](../../../.cursor/rules/stock.mdc) · [integrations.mdc](../../../.cursor/rules/integrations.mdc)

**Ориентиры.** [МойСклад · обмен с Ozon](https://support.moysklad.ru/hc/ru/%D0%BE%D0%BD%D0%BB%D0%B0%D0%B8%D0%BD%20%D1%82%D0%BE%D1%80%D0%B3%D0%BE%D0%B2%D0%BB%D1%8F/%D0%BC%D0%B0%D1%80%D0%BA%D0%B5%D1%82%D0%BF%D0%BB%D0%B5%D0%B8%D1%81%D1%8B/ozon)

Не нашёл типового коннектора Ozon с сопоставлением SKU, заказами, ценами, отменами и контролем запаздывания остатков.

**Как проверить.** Одновременный заказ на площадке и сайте. Сверить доступность, повтор оповещения и отмену из внешнего кабинета.

<a id="F05"></a>
### F05 · Российская маркировка

**Частично** · По спросу

**Linnex.** В WMS есть партии, серии, штрихкоды, GS1 и сканирование. [stock.mdc](../../../.cursor/rules/stock.mdc) · [test_stock_gs1.py](../../../tests/stock/test_stock_gs1.py) · [catalog.mdc](../../../.cursor/rules/catalog.mdc)

**Ориентиры.** [МойСклад · проверка кодов маркировки](https://support.moysklad.ru/hc/ru/%D0%BC%D0%B0%D1%80%D0%BA%D0%B8%D1%80%D0%BE%D0%B2%D0%BA%D0%B0%20%D1%82%D0%BE%D0%B2%D0%B0%D1%80%D0%BE%D0%B2/%D0%BF%D1%80%D0%BE%D0%B2%D0%B5%D1%80%D0%BA%D0%B0_%D0%BA%D0%BE%D0%B4%D0%BE%D0%B2_%D0%BC%D0%B0%D1%80%D0%BA%D0%B8%D1%80%D0%BE%D0%B2%D0%BA%D0%B8) · [МойСклад · маркированный товар на маркетплейсе](https://support.moysklad.ru/hc/ru/%D0%BE%D0%BD%D0%BB%D0%B0%D0%B8%D0%BD%20%D1%82%D0%BE%D1%80%D0%B3%D0%BE%D0%B2%D0%BB%D1%8F/%D0%BC%D0%B0%D1%80%D0%BA%D0%B5%D1%82%D0%BF%D0%BB%D0%B5%D0%B8%D1%81%D1%8B/%D0%BF%D1%80%D0%BE%D0%B4%D0%B0%D0%B6%D0%B0%20%D0%BC%D0%B0%D1%80%D0%BA%D0%B8%D1%80%D0%BE%D0%B2%D0%B0%D0%BD%D0%BD%D1%8B%D1%85%20%D1%82%D0%BE%D0%B2%D0%B0%D1%80%D0%BE%D0%B2%20%D0%BD%D0%B0%20%D0%BC%D0%B0%D1%80%D0%BA%D0%B5%D1%82%D0%BF%D0%BB%D0%B5%D0%B8%D1%81%D0%B0%D1%85/%D1%82%D0%BE%D1%80%D0%B3%D0%BE%D0%B2%D0%BB%D1%8F_%D0%BC%D0%B0%D1%80%D0%BA%D0%B8%D1%80%D0%BE%D0%B2%D0%B0%D0%BD%D0%BD%D1%8B%D0%BC_%D1%82%D0%BE%D0%B2%D0%B0%D1%80%D0%BE%D0%BC_%D0%BD%D0%B0_%D0%BC%D0%B0%D1%80%D0%BA%D0%B5%D1%82%D0%BF%D0%BB%D0%B5%D0%B8%D1%81%D0%B0%D1%85_%D0%BF%D0%BE_fbo)

Распознавание кода не подтверждает обмен с системой маркировки и обработку статусов документа ЭДО. Отраслевые требования проверяются отдельно.

**Как проверить.** Тестовый комплект с неверным, повторным и неприменимым кодами. Оператор видит причину расхождения и статус сверки.

<a id="F06"></a>
### F06 · Работа со скоропортящимися партиями

**Есть** · Сохранить

**Linnex.** Есть сроки партий, FEFO, серийный учёт, размещение, волны, стоимостные слои и терминал сбора данных. [stock.mdc](../../../.cursor/rules/stock.mdc) · [README.md](../../../docs/scenarios/stock/tsd-offline-outbox/stock-tsd-offline-outbox/README.md)

**Ориентиры.** [Odoo · отбор по сроку](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/inventory/shipping_receiving/removal_strategies/fefo.html)

Функциональная основа уже сопоставима по отдельным операциям. Пропускную способность, удобство и точность склада не сравнивал.

**Как проверить.** На трёх партиях проверить приоритет даты изъятия, карантин, частичное исполнение и сверку остатка после работы без связи.

<a id="F07"></a>
### F07 · Автоматическая комплектация волны

**Частично** · По спросу

**Linnex.** Волна формируется из переданных строк с порядком остановок. Есть правила пополнения min/max. [wave_service.py#L41](../../../apps/stock/services/wave_service.py#L41) · [stock.mdc](../../../.cursor/rules/stock.mdc)

**Ориентиры.** [Dynamics 365 · шаблоны волн](https://learn.microsoft.com/en-us/dynamics365/supply-chain/warehousing/wave-templates) · [Dynamics 365 · пополнение под потребность волны](https://learn.microsoft.com/en-us/dynamics365/supply-chain/warehousing/replenishment-strategies)

Не подтверждён набор автоматических шаблонов отбора и выпуска волны по сроку, загрузке и потребности в предварительном пополнении.

**Как проверить.** При нехватке в зоне отбора сформировать пополнение под спрос волны и не выпустить невыполнимое задание.

<a id="F08"></a>
### F08 · Диспетчеризация доставки

**Частично** · По спросу

**Linnex.** Geo рассчитывает адреса, матрицы, маршруты и порядок точек. У витрины есть зона и расчёт пути. Склад знает последовательность остановок. [geo.mdc](../../../.cursor/rules/geo.mdc) · [order_service.py#L362](../../../apps/shop/services/order_service.py#L362) · [wave_service.py#L41](../../../apps/stock/services/wave_service.py#L41)

**Ориентиры.** [Яндекс Маршрутизация · сравнение плана с фактом](https://yandex.ru/routing/doc/ru/delivery/interface/plan-fact) · [Яндекс Маршрутизация · мониторинг маршрутов](https://yandex.ru/routing/doc/ru/delivery/specifics)

Не подтверждено единое распределение заказов по нескольким машинам с окнами, сменами, фактом вручения и анализом опозданий.

**Как проверить.** На двух машинах и десяти заказах исключить превышение вместимости, обработать отмену и сравнить план с фактом по остановкам.

<a id="F09"></a>
### F09 · Выбор склада исполнения

**Частично** · По спросу

**Linnex.** Существуют склады, локации, витрины и маршруты. Они решают разные части операции. [stock.mdc](../../../.cursor/rules/stock.mdc) · [shop.mdc](../../../.cursor/rules/shop.mdc) · [geo.mdc](../../../.cursor/rules/geo.mdc)

**Ориентиры.** [Shopify · правила выбора места исполнения](https://help.shopify.com/en/manual/fulfillment/setup/order-routing/understanding-order-routing)

Не нашёл выбора точки исполнения по остаткам всех строк, числу отправлений и обещанному сроку с объяснением решения.

**Как проверить.** Один склад ближе, другой содержит весь заказ. Выбрать по заданному приоритету, зарезервировать и сохранить объяснение.
