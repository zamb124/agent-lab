# Flows и Sandbox · Передача между графами и возврат к исполнителю

[План](README.md) · [Статусы](checks.csv) · [Авторизация](architecture.md) · [Индекс тестов](existing-tests.md)

**На локальном стенде успешно завершились 70 разных тестов из 16 файлов.** Из них 56 относятся к Flows, 10 к Secrets, 3 к API Access Explorer, 1 к Realtime. Сверены полные идентификаторы pytest, каждый посчитан один раз. Общий стенд несколько раз прерывал прогоны сигналами. Причина прерываний не установлена. Результат собран по завершённым тестам шести запусков.

| Набор | Прошли | Что потребовало повтора |
|---|---:|---|
| Передача между графами, права графа, Secrets, общий доступ и Explorer | 33 | Исправлена подготовка прав для нового теста. Проверка записи через общий доступ прервалась |
| Редактор общего доступа | 1 | Отдельный повтор завершился успешно |
| Права канала, повторные передачи, Sandbox, Secrets и Realtime | 32 | После прерывания остались три сценария Sandbox |
| Возврат от сотрудника родительскому графу | 1 | Успешный запуск занял 18,79 с |
| Ветки и сотрудник Sandbox | 2 | При проверке отката запуск прервался |
| Фиксация версии и откат графа в двух компаниях | 1 | Успешный запуск занял 37,09 с |

В ходе разработки теста выяснилось, что в `FlowCreateRequest` нет поля `permission`. Для отзыва использован сервис синхронизации прав. Уточнено ожидание для отказа внутри RPC по [контракту A2A](../../../.cursor/rules/a2a.mdc). Успешный сценарий подтверждает возврат одного явно переданного решения. Для **FLW-07** сохранён статус **PARTIAL**. Универсальная фильтрация полей по правам получателя остаётся отдельным условием проверки.

## Что проверяется

| Этап | Ожидаемый результат |
|---|---|
| Выбор графа | Именованная ветка наследует право чтения графа в OpenFGA. Для участника без группы получаем отказ. После выдачи группы доступно чтение, редакторские действия запрещены. После отзыва снова получаем отказ. API Access Explorer указывает на членство в группе только во время действия права |
| Начало диалога | Участник компании запускает родительский граф в Sandbox. Дочерняя задача получает номер заявки. Привязка родителя `caption` в переменные дочернего графа не входит |
| Отзыв в паузе | Тест меняет только отношения через `FlowWriteService.sync_access`. Для доступного родителя при закрытом дочернем графе ожидается ошибка JSON-RPC `-32050` с типом и идентификатором дочернего ресурса. При запрете самого входного графа отдельный тест ждёт HTTP 403. Сравниваем состояние дочерней задачи целиком до и после запроса |
| Возобновление | После восстановления доступа отправляем то же сообщение. На этом шаге исполнитель дочернего графа меняется на сотрудника, инициатор сохраняется. Возвращается только `decision` |
| Возврат | Родитель завершает ту же заявку от исходного пользователя. Проверяем метку компании, исполнителя, решение, закрытие дочерней связи и отсутствие полей дочернего графа |
| Личные значения | Отдельный тест обращается к Secrets в контекстах человека и сотрудника. При возврате в обоих направлениях сверяются доступные значения. При смене конфигурации, меняющей исходного исполнителя, продолжение отклоняется |

## Где принимается решение

- [Проверка доступа к графу и ветке](../../../apps/flows/src/services/flow_access_service.py) использует активную компанию, типизированные объекты и `AuthzService.require_can_view`. [Канал](../../../apps/flows/src/channels/base.py) применяет её на входе, при маршрутизации ответа и при запуске дочернего задания от лица фактического исполнителя.
- [Оркестратор](../../../apps/flows/src/services/handoff_orchestrator_service.py) проверяет цель перед передачей и доступ исходного исполнителя к родителю перед изменением его состояния. Для внешнего агента проверяется только локальная запись реестра. Удалённого обмена в тесте нет.
- [Контекст исполнения](../../../apps/flows/src/services/execution_identity.py) строится заново штатным `build_job_context` с проверкой членства в компании. Для возвращения к родителю использованы сохранённые идентификаторы инициатора и исполнителя. Решение о режиме сотрудника принимает общий `resolve_execution_context`.
- [Проверка доступа по группе](../../../tests/flows/api/test_flow_http_authz.py), [диалог через A2A](../../../tests/flows/integration/test_handoff_execution_identity.py) и [личные привязки](../../../tests/flows/integration/test_flow_executor_identity_e2e.py) разделяют проверку авторизации, перенос полей и получение значений. В диалоге заранее заданы ответы модели через тестовую очередь Redis. Использованы синтетические значения.

## Ограничения

Прямой вызов `handback_to_parent` из пробного Python-узла не дал ожидаемого поля решения. Для основного сценария выбран зарегистрированный инструмент диалогового узла. Этот прогон не подтверждает прямой возврат из Python. Для значений Secrets действует политика области видимости и исполнителя. Отдельного объекта OpenFGA на каждый секрет в этой серии не добавляли. Не проверены все типы полей ответа, состав переменных среды гостя, внешняя федерация и визуальное отображение прав в браузере.

## Воспроизведение на локальном стенде

Перед pytest подготовить стенд командой `make test-up`. При совместном использовании дождаться освобождения стенда. Для этой серии сервисы тестового стека перезапущены командой `uv run python -m scripts.testing.stack up --wait-for-stack`. Списки ниже охватывают обе выборки, включая отдельные повторы.

```sh
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings \
  tests/flows/integration/test_handoff_execution_identity.py \
  tests/flows/api/test_flow_http_authz.py \
  tests/flows/integration/test_flow_executor_identity_e2e.py \
  tests/flows/integration/test_flow_tool_handoff_kernel.py \
  tests/flows/integration/test_execution_identity.py \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k4_handback_resumes_parent \
  tests/flows/services/test_handoff_orchestrator_schema.py \
  tests/flows/unit/test_handoff_test_integrity.py \
  tests/flows/unit/test_flow_authz.py \
  tests/frontend/api/test_authz_explorer_api.py \
  tests/flows/integration/test_flow_ui_share_redaction.py

uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings \
  tests/flows/integration/test_sandbox_company_context.py \
  tests/flows/core/auth/test_channel_permissions.py \
  tests/secrets/test_api.py \
  tests/realtime/test_secret_visibility.py \
  tests/flows/api/test_handoff_a2a_multi.py \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k1_handoff_returns_input_required \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k2_user_reply_routes_to_child \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k3_child_ask_user_resume_in_child \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k5_handoff_chain_three_levels \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k7_cancel_parent_cancels_child \
  tests/flows/api/test_handoff_a2a.py::TestHandoffA2A::test_k8_invalid_target_flow_failed
```

Ruff и Basedpyright прошли для восьми изменённых Python-файлов. Модель OpenFGA прошла 14 из 14 сценариев, 97 из 97 проверок и 7 из 7 запросов ListObjects. В общем запуске `make lint` прошли 54 из 56 проверок. Вне изменённых файлов остаются `backend.ratchet_counts` (одно обращение к `os.environ` сверх лимита) и `repo.meaningless_names` (`scripts/testing/resources.py:96`, `tests/realtime/test_office_commands.py:151`).
