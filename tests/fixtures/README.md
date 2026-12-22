# Фикстуры платформы

Для всей платформы, включая UI, используйте `make test` или `make tests`. Для отладки один раз выполните `make test-up`, затем запускайте нужные модули через pytest. [Управление запуском и отчёты](../../docs/research/testing/implementation.md).

## Время жизни

| Владелец | Что разделяется | Что остаётся отдельным |
|---|---|---|
| [Стенд](../../scripts/testing/stack.py) | Сервисы Granian, воркеры TaskIQ, Sandbox и один планировщик по запросу | Число дочерних процессов сервиса задаёт его конфигурация |
| [Прогон](shared_setup.py) | Проверка миграций, бакет S3, системные роли в БД и OpenFGA, по запросу индекс Рунета, граф Geo, квоты localhost для Shop и [сборка TypeScript SDK](../sdk/typescript.py) | Приватный каталог объединяет все контроллеры одного запуска |
| [Снимок example-docs](../../scripts/testing/corpus.py) | Дерево GitHub для гейта и всех воркеров | Отдельный каталог на каждый прогон |
| [Координатор UI](../../scripts/testing/resources.py) | Один процесс браузера на профиль запуска и один прокси Centrifugo для Python UI, включая снимки | Полный прогон и большие UI-наборы прогревают Chromium параллельно со стеком. В остальных случаях профили стартуют по первому запросу |
| Процесс xdist | [Приложения и DI](service_processes.py), пулы соединений, системный WebSocket Realtime, драйвер и соединение Playwright с браузером, локальный HTTP-сервер эмуляторов | В каждом процессе свой event loop и свои объекты Python |
| Тест | Фабрики из этой папки | Контекст браузера, cookies, маршруты эмулятора, его данные, изменяемые бизнес-сущности и очередь MockLLM |

Страницы создаёт [Pages](../ui/pages.py). Закрытие контекста освобождает данные сценария. Отключение воркера оставляет браузер доступным остальным. При самостоятельном pytest ресурсами владеет его контроллер. Внешний координатор освобождает их только после последнего дочернего запуска.

В `make test` этап [подготовки платформы](platform_setup.py) выполняется в уже открытом контейнере DI во время `seed-networkle`. Воркеры открывают локальные пулы и читают результат `platform`. В прямом запуске pytest тот же этап выполняет первый потребитель.

Для общей подготовки с побочными эффектами используйте `shared_setup.once`. Когда от неё зависит выдача тестов, добавьте в [SharedFixture](shared_setup.py) имя фикстуры и уникальное имя файла состояния. Вызывайте `once` в этой фикстуре. Планировщик найдёт всех потребителей по зависимостям pytest. В функцию передавайте действие, результат которого виден другим процессам через общую БД или хранилище. Один процесс выполняет действие. Остальные одновременно читают результат из общего каталога. При отмене, сбое или завершении владельца до публикации все ожидающие получают ошибку. Новая попытка возможна в новом прогоне.

Для Router берите [router_executable](../router/conftest.py) через готовые фикстуры Router. Сборка общая для всех воркеров. Для ключей приложения `application_url` разделяет процесс на время жизни `frontend_app`. У `router_url` адрес эмулятора зависит от сценария, поэтому и процесс принадлежит сценарию. Не запускайте Cargo из теста.

Для сервиса с единственным потребителем используйте `exclusive_slot`. Захватывайте ресурс до регистрации очистки, чтобы освободить его после завершения работы. Сейчас это опрос Telegram, запись LiveKit Egress и фокус нативного окна Desktop. Подготовку данных и чтение результата выносите за пределы захвата, если они независимы от ресурса.

Для дорогого объекта внутри одного event loop используйте [Instances](instances.py). Фабрика получает ключ и регистрирует очистку в стеке владельца до возврата объекта. Одновременные запросы одного ключа получают один экземпляр. Разные сервисы, типы DI и профили браузера могут начинать работу параллельно.

Сбой [Instances](instances.py) закреплён за ключом на время жизни владельца. Запросы получают ошибку одной попытки запуска. Отмена ожидающего потребителя не прерывает работу владельца.

Для Desktop используйте [desktop_binary](../ui/desktop/binaries.py) и `prepare_updater`. Отдельные вызовы Cargo и чтение из изменяемого `target/debug` внутри сценария запрещены. Для проверки входа и обновления до авторизации достаточно `frontend_shell`. Для работы с данными компании используйте `frontend_ui`.

Для окна Companion до входа используйте [desktop_shell](../ui/desktop/conftest.py). Сценарии с чатом или рабочей папкой запрашивают `desktop`. Он добавляет подготовку данных компании и возвращает тот же мост к ядру.

Фабрика аккаунтов создаёт компанию с поддоменом и назначает роли. Страницы `ui_page_company2` и `ui_page_company2_member` создают сессии второй компании. Для её демонстрационных данных запросите `_ui_secondary_resources` явно. Для Sync, Networkle, RAG, Office, Wiki, Worktracker, Stock и `frontend_ui` хватает рабочего пространства Networkle. Stock дополнительно вызывает тот же метод инициализации, что и Idle. Подключение WebSocket проверяет [ui_wait_ws_open](../ui/harness.py). Для своего графа без каталога используйте `flows_shell`. Для примеров, инструментов и Lara запросите `flows_ui`. Для входа до подготовки пространства используйте `frontend_shell`. Повторная регистрация поддомена не нужна.

## Как найти блокирующий тест

При `WAIT_FOR_STACK=1` координатор каждые 15 секунд сообщает PID владельца стенда, PID ожидающего и время в очереди. Сопоставьте этап `stack-wait` с длительностью самого прогона.

Проверьте `reports/tests/<run_id>/resources.json`. В нём записаны владелец, статус и время инициализации общих ресурсов. Две строки с разными профилями браузера отражают две разные конфигурации. Каждая запускается однократно.

При ожидании стенда в stderr видны PID владельца и ожидающего процесса. При долгом захвате внутри pytest ищите `timing BLOCKED`. В каталоге `platform_test_timing_<pid>` поля `waiting` и `held_by` указывают воркер, PID, тест и фазу. Для PostgreSQL поле `blocked_by` содержит PID серверных соединений из `pg_blocking_pids`. Сводка `merged.json` включает ожидания от 250 мс, в том числе прерванные. Сумма времени ожидания воркеров может превышать длительность прогона.

## Выбор фабрики

- [EmbedFactory](embed_e2e.py) привязан к владельцу графа. Для API используйте `embed_id, token = await embeds.session()`. Для исполнения кода берите `stream_embeds`. Для проверок отказа при выпуске токена создайте только конфигурацию через `await embeds.create()`. Фабрика удаляет каждый виджет до отзыва прав на граф.
- [Search](search_platform.py) получает `search_di` из `search_app`. Для интеграции добавьте `search_worker_prerequisites` и [ingest_runet_document](../search/builders.py). Общий индекс переживает тест. Разделяйте документы URL и маркерами. Если проверяете дедупликацию, сверяйте URL каждой волны.
- [LaraTurn](../flows/agent_skills_harness.py) связывает граф, роли, память и квоту с одной компанией `lara_workspace`. Вызывайте `await lara_employee("wiki", queue)` или `await lara_as_owner("flows", queue)`. Каждый вызов получает отдельную сессию автоматически. Для Sync запросите `lara_channel`. Доступность инструментов проверяйте через [captured_tool_names](../flows/fixtures/tools.py). Системный каталог готовит стенд.

- Для SPA используйте `pages` и [AppUI](../ui/harness.py). Маршрут, поддомен воркера и режим `secure_context` берутся из [реестра](../ui/apps.py). Geo и Sync работают на loopback для геолокации и LiveKit RPC. Шлюз `ui_gateway` запрашивается один раз за сессию воркера. Звонок без доступа к камере и микрофону использует `no_media_browser`.
- Для локального HTML используйте `async with browsers.local_page("mobile", scale=2) as page`. [Фабрика](chromium.py) создаёт отдельный контекст без авторизации и закрывает его при выходе. Размеры кадров общие для локальных страниц и SPA.
- [Geo](geo_directory.py) публикует один справочник `geo_directory_ready` для карты, поиска адресов и доставки. Изменение общего поколения помечайте `pytest.mark.geo_import`. Для [частного графа](geo.py) используйте `seed_roads` или `seed_grid`.
- [Версии Flows](../flows/_flow_versions.py) сохраняйте через `save_accessible_flow` в контексте владельца. Для [передачи между графами](../flows/fixtures/handoff.py) используйте `run_handoff`, для [логов и трасс](../flows/fixtures/observability.py) — `observability_di`.
- Для [примеров Flows](../flows/fixtures/editor.py) берите `editor_templates` для проверки схем и `await editor_examples.run("files-create-report", args={"title": title})` для исполнения. Следующему шагу передайте весь результат как `state`. Для собственного исходника используйте `await editor_code.run(code, state=state)`. Слот VM учитывается автоматически.
- Для вызовов между языками берите `editor, ids = cross_language_tools` из [Capabilities](../capabilities/conftest.py). Набор инструментов принадлежит отдельной компании прогона. Для своих инструментов создайте `await EditorCode.isolated(client, frontend_di, language, unique_id=unique_id)`, вызовите `await editor.register_tools(payloads)` и укажите `pytest.mark.sandbox_vm(slots=2)`. Регистрация заканчивается до сборки Go и C#.
- Для [SDK](../sandbox/publication.py) вызывайте `sdk.publish(language, code, actor)`. Для проверки самого запроса есть `sdk.source`. Используйте [общие фикстуры](sandbox.py). Для каждого теста создаётся `sdk_actor`, для прогона загружается `sdk_manifest`, для каждого языка загружаются `sdk_documentation`, `tool_sources` и каталог Flows. В общую публикацию не включайте токен, пользователя или изменяемое состояние сценария.
- Для [Sandbox](../sandbox/tool_vm.py) берите `vm`. Фикстура `publications` разделяет только ID программы по ключу `ProgramKey(company_id, language, source)`. Публикацией управляет `shared_setup.program_id`. Каждый вызов получает отдельный допуск и чистую VM. Параметризуйте язык на уровне теста, чтобы воркеры могли сразу начать разные сборки.
- Для [Embed](embed_e2e.py) запрашивайте `embed_flow` при проверке интерфейса и доступа. Для реальной отправки в API или UI берите `embed_stream`. Программа публикуется один раз, каждый тест получает собственные учётные данные, граф и чистую VM. Не смешивайте прогретые и неподготовленные отправки одной программы в общем пуле.
- [EmbedSite.open](../ui/e2e/embed_host.py) принимает граф целиком. `async with embed_site.open(embed_stream) as site` создаёт виджет через общий `EmbedFactory` по HTTP и удаляет его при выходе. Для S2S используйте `token="proxy"`, для проверки ошибки — `token="missing"`. Для проверки ответа используйте `await site.expect_echo(text)`.
- Для iOS и Android используйте [мобильную сессию](../ui/e2e/mobile_session.py) и [сценарий компании](../ui/e2e/company_scenario.py).
- Для SDK используйте [клиент Codex](../sdk/codex_client.py) и [клиент OAuth](../sdk/oauth_client.py).
- [Capabilities](../capabilities/requests_factory.py) предоставляет `capability_request`, `execution_claims` и `signed_context`. Для изолированного пространства используйте `context = namespace_execution(namespace=namespace)` и `async with capability_context(context)` из [ядра](../../core/context/capability.py). Для генерации Python берите `codegen_request` и передавайте тела функций по порядку в `python_codegen_responses`. Готовность Sandbox уже входит в `sandbox_client`.

- [Shop и Customers](../shop/builders.py) используют `create_shop` для черновика, `published_shop` для витрины, `shop_with_product` для витрины с товаром. Для тела заказа берите `order_body`.
- [NetWorkle](../networkle/builders.py) находит исходный шаблон через `seed_by_id`. [Ответы API](../networkle/e2e/_json_helpers.py) проверяйте через `http_json`, `int_field`, `bool_field`, `float_field`.
- [Sync](../sync/api/_realtime_helpers.py) открывает клиент с сессией через `http_owner`. Повторно передавать заголовки клиента не нужно. Готовность соединения проверяйте через `wait_sync_ws_online` и `wait_sync_ws_offline`.
- [Realtime](../realtime/contracts.py) предоставляет `empty_payload` командам без входных данных. Повторно используйте функцию подготовки для одинаковых запросов к одному ресурсу.

- `async with principal.context()` привязывает сохранённого пользователя и компанию, а при выходе восстанавливает предыдущий контекст. Для Lara берите [lara_owner](../flows/conftest.py). Для одного другого агента вызывайте [install_bundle](../flows/fixtures/bundles.py) в контексте владельца.
- У миграций с параметром `company_id` проверяйте свои строки и точный результат повторного вызова. У общего прогона нет фиксированного числа чужих строк.

- Для выдачи ссылки [share_session](../flows/conftest.py) возвращает пару `flow_id, context_id` после первого хода в Sandbox. Для проверки до первого хода берите `share_flow`. Очистка и учёт слота автоматические.
- Для обязательных полей ответа используйте [required_string, integer_value, object_rows](json_fields.py). Элемент неправильного типа завершает проверку с именем поля и индексом.
- [Состояние Flows](../flows/fixtures/state.py) создаёт `workflow_state`. Передайте только данные, которые влияют на результат. Для общей сессии укажите один `flow_id` и `unique_id`. Для действий от имени текущего пользователя передайте `user_id=require_context().user.user_id`. Для независимых сессий опустите `unique_id` или укажите разные ключи.
- Для [навыков Flows](../flows/agent_skills_harness.py) используйте `async with skill_execution(di, unique_id) as state`. Для Lara берите `lara_skill_session`, она возвращает состояние и хост навыков. Обе фабрики связывают состояние с участником компании и снимают его права при выходе.
- Когда уже есть `CapabilityExecutionContext`, используйте `capability_state(context)`. Фабрика сверяет личность и ветку с исходным контекстом. Для сценариев Lara есть `lara_state` с обязательной веткой и пользователем. Повторный сценарий в той же ветке может задать `suffix`.
- [Граф из узлов кода](../flows/fixtures/code_flow.py) публикует версии под одним уникальным для теста идентификатором. Используйте `pipeline` для цепочки, `start_at` для независимых точек входа и `route` для условных переходов. Каждый запуск получает отдельное состояние через `workflow_state`.
- [Раннер LLM](../flows/fixtures/llm_runner.py) создаёт `make_llm_runner(di=di, node_config=config)`. Дополнительно доступны `tools`, `llm`, `prompt` и `llm_node`. Для прямого вызова встроенного инструмента используйте `di.tool_registry.require_builtin(name)`. Экспорт из модуля инструмента не содержит клиентов.
- [Контроль владельцев](../scripts/test_fixture_ownership.py) проверяет прямые вызовы конструкторов, короткие функции, которые только возвращают `workflow_state`, и повторяющиеся тела фикстур и модульных функций от двух инструкций или пяти строк. Для проверки формата сохранённых данных используйте настоящую десериализацию модели.

- Внутри процесса используйте [asgi_client](clients.py). Параметр `peer_id=unique_id` задаёт одинаковый адрес сокета и заголовка прокси для проверок клиентских квот. Для проверки реального сетевого маршрута выбирайте `flows_client_http`, `shop_client_http` или другой клиент сервиса. `ServiceClients` разделяет транспорт, каждый клиент владеет своими cookies.
- [Accounts](auth.py) задаёт две компании с разными владельцами и участниками. Идентификаторы и заголовки `Principal` берутся из проверенной сессии. Для изменяющих данные сценариев используйте `seed_principal` с `unique_id`. UI использует компании конкретного воркера. Страницы системного администратора получают `system_admin_page_token`.
- [Geo и Shop](geo.py) используют `Road`, `seed_roads` и `seed_grid`. Задайте координаты вершин один раз. Для собственного поколения берите [worker_generation](../geo/generation.py). Фикстуры [engine, routing, admin](../geo/conftest.py) разделяют движок в пределах сценария. Сброс источника, регион и адреса принадлежат [фабрикам импорта](../geo/sources.py).
- [Shop](../shop/builders.py) создаёт опубликованный магазин через `published_shop`, магазин с товаром через `shop_with_product`. Для добавления товара и сборки заказа используйте `create_product` и `order_body`. Магазин `zoned_shop` общий только для чтения. Для изменения настроек создайте отдельный магазин.
- [NetWorkle](networkle_test_setup.py) использует `networkle_workspace` для API и UI. `Accounts.prepare_companies` запускает подготовку двух компаний параллельно. `networkle_client` создаёт отдельное пространство `g_{unique_id}` в каждой. Для нового сценария используй клиент и заголовки той же компании.
- [GreenMail](../core/mail/accounts.py) создаёт владельца через `greenmail_owner(di, unique_id, prefix=...)`. Для коллеги той же компании есть `bind_greenmail_user`. В API и UI проверяйте доставку через [imap_uids и imap_fetch_raw](../core/mail/greenmail.py). Без `timeout` читается один снимок. С ним одна сессия ждёт письмо до срока. Для запрета отправки проверяйте весь пустой INBOX уникального получателя без фильтра темы.
- [Браузеры](chromium.py) открываются по требованию. Для обычного UI есть `page`, `ui_page_system`, `ui_page_system_member`, `ui_page_company2`, `ui_page_company2_member`. Для дополнительного пользователя передайте его токен в `ui_authenticated_page_factory`. Сценариям без доступа к микрофону нужен профиль `chromium-no-media`.
- [EmulatorServer](emulators.py) выдаёт приложению с новым хранилищем временный адрес внутри `with emulator_server.serve(app) as url`. Прежний маршрут после выхода из блока недоступен. Примеры есть в [Google](google_api_emulator/handle.py) и [провайдерах телефона](phone_verification_emulator/handle.py).
- Для OpenAI-совместимого провайдера используйте [openai_api](openai_emulator.py). Настройте `models` через `sse_text`, `json_reply` или `rate_limited`, передайте клиенту `base_url` и проверьте `requests`. Для текстового сообщения есть [text_message](messages.py).
- Получайте адреса и проверяйте процессы через [live_stack](services.py). В управляемом запуске стек один раз подтверждает готовность HTTP и очередей. Для отдельного pytest после `make test-up` первая проверка выполняется один раз на процесс и сервис.
- Для Flows integration используйте [queued_flows](../flows/fixtures/taskiq.py) с `real_taskiq`. Вызов `tool(config, args)` получает независимое состояние. Для графа создайте `session = queued_flows.session(flow_id)`. Повторяйте `await session.send(text)` только после `input-required`. Фабрика уже подключает воркер и резервирует одну VM.
- Для реальной очереди укажите `@pytest.mark.real_taskiq` и зависимость от соответствующего воркера. `taskiq_scheduler` нужен только для запуска по расписанию. Обращение из UI и backend возвращает один PID до остановки стека.

## Добавление сервиса

1. Зарегистрируйте HTTP-сервис в [стеке](../../scripts/testing/stack.py), очередь TaskIQ в [WORKERS](../../apps/worker_manifest/__init__.py). Локальный и тестовый запуск читают один реестр очередей. В стеке задайте только отличия тестового окружения и числа процессов.
2. В [services.py](services.py) или [workers.py](workers.py) запросите готовность по имени из реестра. Фикстуры получают порт или поток из манифеста работающего стека.
3. Добавьте клиент через [clients.py](clients.py), если он нужен. Зарегистрируйте новый модуль фикстур один раз в [корневом conftest](../conftest.py).

Манифест стека хранится в `/tmp/platform_test_stack.json`, логи в `/tmp/platform_test_stack/`. Для диагностики используйте `uv run python -m scripts.testing.stack status`.
