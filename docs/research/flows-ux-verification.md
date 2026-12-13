# Flows · проверка пользовательских путей · 13 декабря 2026

[План изменений](flows-ux-plan.md#progress) · [Экраны и требования](flows-ux-plan.md#screens)

На локальном стенде пройдено **116 из 120** разных проверок UI. Из них **65 из 68** сценариев справки и **51 из 52** дополнительных проверок. Сведены несколько прогонов pytest. Для одной проверки учитывается последний результат, включая повтор после исправления. Исходные данные синтетические.

Для каждой инструкции проверены парность RU и EN, последовательность номеров и ссылка на PNG с ненулевыми размерами на каждом шаге. Всего 308 шагов на язык и 308 разных файлов со снимками. Ссылки в столбце теста открывают файл с реализацией. Успех означает прохождение утверждений теста. Он не подтверждает понятность текста для новичка, качество каждого пикселя, доступность со скринридером и поведение конкретной компании в продакшене.

## Инструкции и соответствующие тесты

| ID | Задача | Шагов | Тест | Статус |
|---|---|---:|---|---|
| D01 | [Знакомство с Flows: главная и каталог агентов](../scenarios/flows/getting-started/flows-home-tour/README.md) · [EN](../scenarios/flows/getting-started/flows-home-tour/README.en.md) | 7 | [home_tour](../../tests/ui/e2e/test_flows_getting_started.py) | Пройден |
| D02 | [Чат с Lara — помощником платформы](../scenarios/flows/getting-started/chat-with-lara/README.md) · [EN](../scenarios/flows/getting-started/chat-with-lara/README.en.md) | 4 | [chat_with_lara](../../tests/ui/e2e/test_flows_getting_started.py) | Пройден |
| D03 | [Создаём первого агента из шаблона](../scenarios/flows/getting-started/create-first-agent/README.md) · [EN](../scenarios/flows/getting-started/create-first-agent/README.en.md) | 4 | [create_first_agent](../../tests/ui/e2e/test_flows_getting_started.py) | Пройден |
| D04 | [Тестируем агента в чате](../scenarios/flows/execution/test-agent-in-chat/README.md) · [EN](../scenarios/flows/execution/test-agent-in-chat/README.en.md) | 3 | [test_agent_in_chat](../../tests/ui/e2e/test_flows_execution.py) | **Сбой** |
| D05 | [Студия и схема: два режима редактора](../scenarios/flows/editor/agent-focus-vs-canvas/README.md) · [EN](../scenarios/flows/editor/agent-focus-vs-canvas/README.en.md) | 5 | [agent_focus_vs_canvas](../../tests/ui/e2e/test_flows_editor.py) | Пройден |
| D06 | [Настраиваем ответы агента: промпт и модель](../scenarios/flows/editor/configure-agent-answers/README.md) · [EN](../scenarios/flows/editor/configure-agent-answers/README.en.md) | 6 | [configure_agent_answers](../../tests/ui/e2e/test_flows_editor.py) | Пройден |
| D07 | [Развилка в диалоге: условия на связях](../scenarios/flows/editor/branch-by-condition/README.md) · [EN](../scenarios/flows/editor/branch-by-condition/README.en.md) | 5 | [branch_by_condition](../../tests/ui/e2e/test_flows_editor.py) | Пройден |
| D08 | [Наводим порядок в большом графе](../scenarios/flows/editor/organize-large-graph/README.md) · [EN](../scenarios/flows/editor/organize-large-graph/README.en.md) | 6 | [organize_large_graph](../../tests/ui/e2e/test_flows_editor.py) | Пройден |
| D09 | [Экспериментируем в ветке](../scenarios/flows/operations/experiment-with-branches/README.md) · [EN](../scenarios/flows/operations/experiment-with-branches/README.en.md) | 4 | [experiment_with_branches](../../tests/ui/e2e/test_flows_operations.py) | Пройден |
| D10 | [Переиспользуем настройки и файлы](../scenarios/flows/data/reuse-with-resources/README.md) · [EN](../scenarios/flows/data/reuse-with-resources/README.en.md) | 4 | [reuse_with_resources](../../tests/ui/e2e/test_flows_data.py) | Пройден |
| D11 | [Подключаем ресурс контекста модели](../scenarios/flows/data/llm-context-resource/README.md) · [EN](../scenarios/flows/data/llm-context-resource/README.en.md) | 5 | [llm_context_resource](../../tests/ui/e2e/test_flows_data.py) | Пройден |
| D12 | [Параметры и секреты агента](../scenarios/flows/data/parameters-and-secrets/README.md) · [EN](../scenarios/flows/data/parameters-and-secrets/README.en.md) | 4 | [parameters_and_secrets](../../tests/ui/e2e/test_flows_data.py) | Пройден |
| D13 | [Переход из агента в его память: один клик](../scenarios/flows/agent-memory/agent-memory-transition/README.md) · [EN](../scenarios/flows/agent-memory/agent-memory-transition/README.en.md) | 7 | [agent_memory_transition](../../tests/ui/e2e/test_flows_agent_memory_transition.py) | Пройден |
| D14 | [Мозг памяти в чате агента](../scenarios/flows/agent-memory/chat-memory-brain/README.md) · [EN](../scenarios/flows/agent-memory/chat-memory-brain/README.en.md) | 4 | [chat_memory_brain](../../tests/ui/e2e/test_flows_chat_memory_brain.py) | **Сбой** |
| D15 | [Мозг памяти в embed-виджете агента](../scenarios/flows/agent-memory/embed-memory-brain/README.md) · [EN](../scenarios/flows/agent-memory/embed-memory-brain/README.en.md) | 3 | [test_embed_memory_brain](../../tests/ui/e2e/test_embed_memory_brain.py) | Пройден |
| D16 | [Создаём Skill «Возврат заказа»](../scenarios/flows/nodes/manage-agent-skills/README.md) · [EN](../scenarios/flows/nodes/manage-agent-skills/README.en.md) | 5 | [manage_agent_skills](../../tests/ui/e2e/test_flows_skills.py) | Пройден |
| D17 | [Подключаем Skill к агенту](../scenarios/flows/nodes/attach-skills-to-agent/README.md) · [EN](../scenarios/flows/nodes/attach-skills-to-agent/README.en.md) | 5 | [attach_skills_to_agent](../../tests/ui/e2e/test_flows_skills.py) | Пройден |
| D18 | [Skill активируется в чате](../scenarios/flows/execution/skills-unlock-in-chat/README.md) · [EN](../scenarios/flows/execution/skills-unlock-in-chat/README.en.md) | 4 | [skills_unlock_in_chat](../../tests/ui/e2e/test_flows_skills.py) | Пройден |
| D19 | [Дублируем и правим Skill](../scenarios/flows/nodes/duplicate-and-edit-skill/README.md) · [EN](../scenarios/flows/nodes/duplicate-and-edit-skill/README.en.md) | 4 | [duplicate_and_edit_skill](../../tests/ui/e2e/test_flows_skills.py) | Пройден |
| D20 | [Даём агенту инструменты](../scenarios/flows/nodes/add-agent-tools/README.md) · [EN](../scenarios/flows/nodes/add-agent-tools/README.en.md) | 4 | [add_agent_tools](../../tests/ui/e2e/test_flows_nodes_llm.py) | Пройден |
| D21 | [План шагов агента через Skill](../scenarios/flows/nodes/agent-plan-via-skill/README.md) · [EN](../scenarios/flows/nodes/agent-plan-via-skill/README.en.md) | 6 | [agent_plan_via_skill](../../tests/ui/e2e/test_flows_agent_plan.py) | Пройден |
| D22 | [План шагов агента через инструменты](../scenarios/flows/nodes/agent-plan-via-tools/README.md) · [EN](../scenarios/flows/nodes/agent-plan-via-tools/README.en.md) | 6 | [agent_plan_via_tools](../../tests/ui/e2e/test_flows_agent_plan.py) | Пройден |
| D23 | [Собираем агента из под-агентов](../scenarios/flows/nodes/compose-orchestrator/README.md) · [EN](../scenarios/flows/nodes/compose-orchestrator/README.en.md) | 4 | [compose_orchestrator](../../tests/ui/e2e/test_flows_nodes_composition.py) | Пройден |
| D24 | [Передаём диалог между агентами](../scenarios/flows/nodes/agent-handoff/README.md) · [EN](../scenarios/flows/nodes/agent-handoff/README.en.md) | 7 | [agent_handoff](../../tests/ui/e2e/test_flows_nodes_composition.py) | Пройден |
| D25 | [Вызываем внешнего агента](../scenarios/flows/nodes/call-remote-agent/README.md) · [EN](../scenarios/flows/nodes/call-remote-agent/README.en.md) | 4 | [call_remote_agent](../../tests/ui/e2e/test_flows_nodes_integrations.py) | Пройден |
| D26 | [Добавляем самопроверку ответа](../scenarios/flows/nodes/add-answer-review/README.md) · [EN](../scenarios/flows/nodes/add-answer-review/README.en.md) | 4 | [add_answer_review](../../tests/ui/e2e/test_flows_nodes_composition.py) | Пройден |
| D27 | [Как настроить проверку качества и увидеть вердикт в чате](../scenarios/flows/execution/reflection-result-in-chat/README.md) · [EN](../scenarios/flows/execution/reflection-result-in-chat/README.en.md) | 6 | [reflection_result_in_chat](../../tests/ui/e2e/test_flows_execution.py) | Пройден |
| D28 | [Строгий JSON-ответ агента](../scenarios/flows/nodes/structured-answer/README.md) · [EN](../scenarios/flows/nodes/structured-answer/README.en.md) | 4 | [structured_answer](../../tests/ui/e2e/test_flows_nodes_llm.py) | Пройден |
| D29 | [Подключаем внешние аккаунты](../scenarios/flows/setup/connect-oauth-integrations/README.md) · [EN](../scenarios/flows/setup/connect-oauth-integrations/README.en.md) | 4 | [connect_oauth_integrations](../../tests/ui/e2e/test_flows_setup.py) | Пройден |
| D30 | [Управляем MCP-серверами компании](../scenarios/flows/setup/manage-mcp-servers/README.md) · [EN](../scenarios/flows/setup/manage-mcp-servers/README.en.md) | 4 | [manage_mcp_servers](../../tests/ui/e2e/test_flows_setup.py) | Пройден |
| D31 | [Подключаем MCP-инструмент](../scenarios/flows/nodes/connect-mcp-tool/README.md) · [EN](../scenarios/flows/nodes/connect-mcp-tool/README.en.md) | 4 | [connect_mcp_tool](../../tests/ui/e2e/test_flows_nodes_integrations.py) | Пройден |
| D32 | [Подключаем сервис отслеживания заказов](../scenarios/flows/nodes/call-order-tracking-api/README.md) · [EN](../scenarios/flows/nodes/call-order-tracking-api/README.en.md) | 4 | [call_order_tracking_api](../../tests/ui/e2e/test_flows_nodes_integrations.py) | Пройден |
| D33 | [Отправляем ответ в Telegram](../scenarios/flows/nodes/notify-in-telegram/README.md) · [EN](../scenarios/flows/nodes/notify-in-telegram/README.en.md) | 4 | [notify_in_telegram](../../tests/ui/e2e/test_flows_nodes_integrations.py) | Пройден |
| D34 | [Обрабатываем данные кодом](../scenarios/flows/nodes/process-with-code/README.md) · [EN](../scenarios/flows/nodes/process-with-code/README.en.md) | 4 | [process_with_code](../../tests/ui/e2e/test_flows_nodes_integrations.py) | Пройден |
| D35 | [Как редактор кода подсказывает методы как IDE](../scenarios/flows/nodes/code-editor-completions/README.md) · [EN](../scenarios/flows/nodes/code-editor-completions/README.en.md) | 4 | [code_editor_completions_scenario](../../tests/ui/e2e/test_flows_code_lsp.py) | Пройден |
| D36 | [Как вставить готовый пример кода в ноду](../scenarios/flows/nodes/code-examples-library/README.md) · [EN](../scenarios/flows/nodes/code-examples-library/README.en.md) | 7 | [code_examples_library_scenario](../../tests/ui/e2e/test_flows_code_examples.py) | Пройден |
| D37 | [Запуск своего кода в агенте](../scenarios/flows/nodes/test_flows_nodes_code_agent__test_flows_code_agent_scenario/README.md) · [EN](../scenarios/flows/nodes/test_flows_nodes_code_agent__test_flows_code_agent_scenario/README.en.md) | 7 | [code_agent_scenario](../../tests/ui/e2e/test_flows_nodes_code_agent.py) | Пройден |
| D38 | [Передаём сложный случай оператору](../scenarios/flows/nodes/escalate-to-operator/README.md) · [EN](../scenarios/flows/nodes/escalate-to-operator/README.en.md) | 4 | [escalate_to_operator](../../tests/ui/e2e/test_flows_hitl.py) | Пройден |
| D39 | [Агент сам зовёт оператора](../scenarios/flows/nodes/agent-decides-to-escalate/README.md) · [EN](../scenarios/flows/nodes/agent-decides-to-escalate/README.en.md) | 4 | [agent_decides_to_escalate](../../tests/ui/e2e/test_flows_hitl.py) | Пройден |
| D40 | [Что видит покупатель, пока ждёт оператора](../scenarios/flows/execution/customer-waits-for-operator/README.md) · [EN](../scenarios/flows/execution/customer-waits-for-operator/README.en.md) | 4 | [customer_waits_for_operator](../../tests/ui/e2e/test_flows_hitl.py) | Пройден |
| D41 | [Агент ставит фоновую задачу команде](../scenarios/flows/nodes/agent-logs-background-task/README.md) · [EN](../scenarios/flows/nodes/agent-logs-background-task/README.en.md) | 4 | [agent_logs_background_task](../../tests/ui/e2e/test_flows_hitl.py) | Пройден |
| D42 | [Смотрим передачу оператору в истории выполнения](../scenarios/flows/execution/trace-operator-handoff/README.md) · [EN](../scenarios/flows/execution/trace-operator-handoff/README.en.md) | 4 | [trace_operator_handoff](../../tests/ui/e2e/test_flows_hitl.py) | Пройден |
| D43 | [Покупатель пишет, пока оператор ведёт диалог](../scenarios/flows/operators/hitl-customer-writes-during-takeover/README.md) · [EN](../scenarios/flows/operators/hitl-customer-writes-during-takeover/README.en.md) | 4 | [test_hitl_user_takeover_append](../../tests/ui/e2e/test_hitl_user_surfaces.py) | Пройден |
| D44 | [Ожидание оператора в виджете на сайте](../scenarios/flows/operators/hitl-embed-waiting-banner/README.md) · [EN](../scenarios/flows/operators/hitl-embed-waiting-banner/README.en.md) | 4 | [test_hitl_embed_single_reply_wait](../../tests/ui/e2e/test_hitl_user_surfaces.py) | Пройден |
| D45 | [Ожидание оператора в тестовом запуске](../scenarios/flows/operators/hitl-test-run-waiting/README.md) · [EN](../scenarios/flows/operators/hitl-test-run-waiting/README.en.md) | 4 | [test_hitl_test_run_single_reply_wait](../../tests/ui/e2e/test_hitl_user_surfaces.py) | Пройден |
| D46 | [Настройки чата для покупателей](../scenarios/flows/operations/chat-settings-for-customers/README.md) · [EN](../scenarios/flows/operations/chat-settings-for-customers/README.en.md) | 4 | [chat_settings_for_customers](../../tests/ui/e2e/test_flows_operations.py) | Пройден |
| D47 | [Настраиваем голос и лимиты](../scenarios/flows/operations/voice-and-limits/README.md) · [EN](../scenarios/flows/operations/voice-and-limits/README.en.md) | 2 | [voice_and_limits](../../tests/ui/e2e/test_flows_operations.py) | **Сбой** |
| D48 | [Включаем агента как AI-сотрудника](../scenarios/flows/operations/enable-flow-employee/README.md) · [EN](../scenarios/flows/operations/enable-flow-employee/README.en.md) | 6 | [enable_flow_employee](../../tests/ui/e2e/test_flow_employee_ui.py) | Пройден |
| D49 | [Публикуем и управляем агентом](../scenarios/flows/operations/publish-and-operate/README.md) · [EN](../scenarios/flows/operations/publish-and-operate/README.en.md) | 5 | [publish_and_operate](../../tests/ui/e2e/test_flows_operations.py) | Пройден |
| D50 | [Делимся демо агента по ссылке](../scenarios/flows/api/share-demo-link/README.md) · [EN](../scenarios/flows/api/share-demo-link/README.en.md) | 4 | [share_demo_link](../../tests/ui/e2e/test_flows_api.py) | Пройден |
| D51 | [Встраиваем агента на сайт](../scenarios/flows/api/embed-agent-on-site/README.md) · [EN](../scenarios/flows/api/embed-agent-on-site/README.en.md) | 4 | [embed_agent_on_site](../../tests/ui/e2e/test_embed_autoload_browser.py) | Пройден |
| D52 | [Первый запрос к агенту через API Console](../scenarios/flows/api/api-first-request/README.md) · [EN](../scenarios/flows/api/api-first-request/README.en.md) | 4 | [api_first_request](../../tests/ui/e2e/test_flows_api.py) | Пройден |
| D53 | [Синхронный и асинхронный вызов через API Console](../scenarios/flows/api/api-sync-async/README.md) · [EN](../scenarios/flows/api/api-sync-async/README.en.md) | 4 | [api_sync_async](../../tests/ui/e2e/test_flows_api.py) | Пройден |
| D54 | [Находим и продолжаем прошлые диалоги](../scenarios/flows/execution/find-past-sessions/README.md) · [EN](../scenarios/flows/execution/find-past-sessions/README.en.md) | 4 | [find_past_sessions](../../tests/ui/e2e/test_flows_execution.py) | Пройден |
| D55 | [Отлаживаем агента по шагам](../scenarios/flows/execution/debug-with-breakpoints/README.md) · [EN](../scenarios/flows/execution/debug-with-breakpoints/README.en.md) | 4 | [debug_with_breakpoints](../../tests/ui/e2e/test_flows_execution.py) | Пройден |
| D56 | [Разбираем, что произошло: трейсы и логи](../scenarios/flows/execution/inspect-traces-logs/README.md) · [EN](../scenarios/flows/execution/inspect-traces-logs/README.en.md) | 4 | [inspect_traces_logs](../../tests/ui/e2e/test_flows_execution.py) | Пройден |
| D57 | [Возвращаемся к прошлому состоянию](../scenarios/flows/execution/time-travel-history/README.md) · [EN](../scenarios/flows/execution/time-travel-history/README.en.md) | 4 | [time_travel_history](../../tests/ui/e2e/test_flows_execution.py) | Пройден |
| D58 | [Первый тест качества агента](../scenarios/flows/evaluation/eval-first-case/README.md) · [EN](../scenarios/flows/evaluation/eval-first-case/README.en.md) | 4 | [eval_first_case](../../tests/ui/e2e/test_flows_evaluation.py) | Пройден |
| D59 | [Собираем кейс из нескольких turns](../scenarios/flows/evaluation/eval-case-turns-inputs/README.md) · [EN](../scenarios/flows/evaluation/eval-case-turns-inputs/README.en.md) | 4 | [eval_case_turns_and_input_kinds](../../tests/ui/e2e/test_flows_evaluation.py) | Пройден |
| D60 | [Оцениваем ответ судьёй LLM](../scenarios/flows/evaluation/eval-llm-judge-score/README.md) · [EN](../scenarios/flows/evaluation/eval-llm-judge-score/README.en.md) | 4 | [eval_llm_judge_create_and_run](../../tests/ui/e2e/test_flows_evaluation.py) | Пройден |
| D61 | [Запускаем тесты и сравниваем версии](../scenarios/flows/evaluation/eval-run-compare/README.md) · [EN](../scenarios/flows/evaluation/eval-run-compare/README.en.md) | 4 | [eval_run_compare](../../tests/ui/e2e/test_flows_evaluation.py) | Пройден |
| D62 | [Следим за качеством в работе](../scenarios/flows/evaluation/eval-monitor-quality/README.md) · [EN](../scenarios/flows/evaluation/eval-monitor-quality/README.en.md) | 4 | [eval_monitor_quality](../../tests/ui/e2e/test_flows_evaluation.py) | Пройден |
| D63 | [Что такое триггеры и как начать их настраивать](../scenarios/flows/triggers/agent-triggers-overview/README.md) · [EN](../scenarios/flows/triggers/agent-triggers-overview/README.en.md) | 5 | [agent_triggers_overview](../../tests/ui/e2e/test_flows_triggers.py) | Пройден |
| D64 | [Запускаем агента по расписанию (cron)](../scenarios/flows/triggers/schedule-daily-run/README.md) · [EN](../scenarios/flows/triggers/schedule-daily-run/README.en.md) | 5 | [schedule_daily_run](../../tests/ui/e2e/test_flows_triggers.py) | Пройден |
| D65 | [Подключаем Telegram-бота к агенту](../scenarios/flows/triggers/telegram-auto-reply/README.md) · [EN](../scenarios/flows/triggers/telegram-auto-reply/README.en.md) | 5 | [telegram_auto_reply](../../tests/ui/e2e/test_flows_triggers.py) | Пройден |
| D66 | [Запускаем агента по HTTP webhook](../scenarios/flows/triggers/webhook-trigger/README.md) · [EN](../scenarios/flows/triggers/webhook-trigger/README.en.md) | 5 | [webhook_trigger](../../tests/ui/e2e/test_flows_triggers.py) | Пройден |
| D67 | [Запускаем агента по входящим письмам](../scenarios/flows/triggers/email-orders-trigger/README.md) · [EN](../scenarios/flows/triggers/email-orders-trigger/README.en.md) | 6 | [email_orders_trigger](../../tests/ui/e2e/test_flows_triggers.py) | Пройден |
| D68 | [Запускаем агента по событию платформы с фильтром](../scenarios/flows/triggers/platform-event-filters/README.md) · [EN](../scenarios/flows/triggers/platform-event-filters/README.en.md) | 5 | [platform_event_filters](../../tests/ui/e2e/test_flows_triggers.py) | Пройден |

## Дополнительные проверки

| Модуль | Проверка | Статус |
|---|---|---|
| [embed_autoload_browser](../../tests/ui/e2e/test_embed_autoload_browser.py) | `embed_autoload_host_proxy_mints_session_token_s2s` | Пройден |
| [embed_autoload_browser](../../tests/ui/e2e/test_embed_autoload_browser.py) | `embed_autoload_script_mounts_chat_and_streams_reply` | Пройден |
| [embed_autoload_browser](../../tests/ui/e2e/test_embed_autoload_browser.py) | `embed_autoload_toggle_opens_chat_without_launcher` | Пройден |
| [embed_autoload_browser](../../tests/ui/e2e/test_embed_autoload_browser.py) | `embed_missing_token_url_fires_error` | Пройден |
| [embed_autoload_browser](../../tests/ui/e2e/test_embed_autoload_browser.py) | `embed_page_presentation_streams_reply` | Пройден |
| [embed_autoload_browser](../../tests/ui/e2e/test_embed_autoload_browser.py) | `embed_site_all_live_attrs_host_api_and_message` | Пройден |
| [flow_ui_branch_run](../../tests/ui/e2e/test_flow_ui_branch_run.py) | `branch_chat_sends_turns_on_its_branch` | Пройден |
| [flow_ui_continuity_dense](../../tests/ui/e2e/test_flow_ui_continuity_dense.py) | `flow_ui_composer_typing_does_not_invoke_flow` | Пройден |
| [flow_ui_continuity_dense](../../tests/ui/e2e/test_flow_ui_continuity_dense.py) | `flow_ui_interface_multi_page_survives_publish_and_reopen` | Пройден |
| [flow_ui_continuity_dense](../../tests/ui/e2e/test_flow_ui_continuity_dense.py) | `flow_ui_runtime_multi_page_nav_after_publish` | Пройден |
| [flow_ui_continuity_dense](../../tests/ui/e2e/test_flow_ui_continuity_dense.py) | `flow_ui_share_viewer_has_no_composer` | Пройден |
| [flow_ui_interface_authoring](../../tests/ui/e2e/test_flow_ui_interface_authoring.py) | `flow_ui_interface_add_panel_inserts_text_input_and_selects_it` | Пройден |
| [flow_ui_interface_authoring](../../tests/ui/e2e/test_flow_ui_interface_authoring.py) | `flow_ui_interface_agent_card_properties_expose_image_url` | Пройден |
| [flow_ui_interface_authoring](../../tests/ui/e2e/test_flow_ui_interface_authoring.py) | `flow_ui_interface_editor_undo_redo_after_add` | Пройден |
| [flow_ui_interface_editor](../../tests/ui/e2e/test_flow_ui_interface_editor.py) | `flow_ui_interface_editor_opens_with_canvas_and_problems` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_new_screen_creates_separate_context` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_reply_survives_reload_same_context` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_second_tab_same_context_shows_same_conversation` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_share_expiry_blocks_viewer_bootstrap` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_share_redacts_state_path_for_viewer` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_share_revoke_blocks_viewer_bootstrap` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_share_revoke_from_owner_ui_blocks_viewer` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_share_viewer_opens_same_context_read_only` | Пройден |
| [flow_ui_reopen_and_share](../../tests/ui/e2e/test_flow_ui_reopen_and_share.py) | `flow_ui_share_writer_continues_same_context` | Пройден |
| [flows_chat_page](../../tests/ui/e2e/test_flows_chat_page.py) | `flows_chat_page_cancel_active_task` | Пройден |
| [flows_chat_page](../../tests/ui/e2e/test_flows_chat_page.py) | `flows_chat_page_new_chat_clears_thread` | Пройден |
| [flows_chat_page](../../tests/ui/e2e/test_flows_chat_page.py) | `flows_chat_page_send_and_stream_reply` | Пройден |
| [flows_chat_page](../../tests/ui/e2e/test_flows_chat_page.py) | `flows_chat_page_task_feed_after_reply` | Пройден |
| [flows_chat_page](../../tests/ui/e2e/test_flows_chat_page.py) | `flows_chat_page_typing_does_not_invoke_flow` | Пройден |
| [flows_code_lsp](../../tests/ui/e2e/test_flows_code_lsp.py) | `flows_code_editor_httpx_import_shows_diagnostic` | Пройден |
| [flows_code_lsp](../../tests/ui/e2e/test_flows_code_lsp.py) | `flows_code_editor_javascript_lodash_completion` | Пройден |
| [flows_code_lsp](../../tests/ui/e2e/test_flows_code_lsp.py) | `flows_raw_json_modal_does_not_open_lsp_session` | Пройден |
| [flows_data_table_node](../../tests/ui/e2e/test_flows_data_table_node.py) | `flows_data_table_node_opens_documents_viewer` | Пройден |
| [flows_editor](../../tests/ui/e2e/test_flows_editor.py) | `flows_graph_draft_survives_reload_without_publishing` | Пройден |
| [flows_getting_started](../../tests/ui/e2e/test_flows_getting_started.py) | `lara_is_attached_in_all_platform_spa_shells` | Пройден |
| [flows_helpers_smoke](../../tests/ui/e2e/test_flows_helpers_smoke.py) | `flows_canvas_wiring_smoke` | Пройден |
| [flows_helpers_smoke](../../tests/ui/e2e/test_flows_helpers_smoke.py) | `flows_edge_condition_and_run_mode_smoke` | Пройден |
| [flows_llm_node_memory_scope](../../tests/ui/e2e/test_flows_llm_node_memory_scope.py) | `llm_node_memory_section_attach_writes_scope_semantics` | Пройден |
| [flows_memory_capture_scope](../../tests/ui/e2e/test_flows_memory_capture_scope.py) | `capture_scope_selector_in_memory_resource_editor` | Пройден |
| [flows_nodes_code_agent](../../tests/ui/e2e/test_flows_nodes_code_agent.py) | `flows_code_agent_inspector` | Пройден |
| [flows_rag_node](../../tests/ui/e2e/test_flows_rag_node.py) | `flows_rag_node_documents_and_search` | Пройден |
| [hitl_custom_ui](../../tests/ui/e2e/test_hitl_custom_ui.py) | `hitl_custom_form_submit_is_operator_ask` | **Сбой** |
| [hitl_custom_ui](../../tests/ui/e2e/test_hitl_custom_ui.py) | `hitl_custom_ui_host_composer_completes` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_activity_comment_not_in_customer_feed` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_composer_readonly_after_done` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_crm_open_in_tasks` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_inbox_panel_takeover_send` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_operator_attach_file` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_operator_without_queue_access` | Пройден |
| [hitl_operator_matrix](../../tests/ui/e2e/test_hitl_operator_matrix.py) | `hitl_single_reply_empty_complete_rejected` | Пройден |
| [hitl_user_surfaces](../../tests/ui/e2e/test_hitl_user_surfaces.py) | `hitl_embed_takeover_user_and_operator` | Пройден |
| [hitl_user_surfaces](../../tests/ui/e2e/test_hitl_user_surfaces.py) | `hitl_test_run_takeover_user_send` | Пройден |
