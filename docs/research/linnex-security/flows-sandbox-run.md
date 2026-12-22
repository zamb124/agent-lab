# Flows, Sandbox и Secrets · локальный стенд

[План](README.md) · [Общие требования OpenFGA](architecture.md) · [Статус проверок](checks.csv)

Серия `flows-sandbox-01` от 21 декабря 2026 года. Рабочее дерево на базе `d889eb62f` с незакоммиченными изменениями. Стенд поднят через `make test-up` на macOS arm64 с тестовым узлом Sandbox. Миграции применены. В проверках использовались только тестовые учётные записи, синтетические переменные и локальный OpenFGA. Боевой linnex.io не проверялся.

## Что подтверждено

| Контракт | Наблюдение | Граница вывода |
|---|---|---|
| SEC-01 | В двух компаниях созданы независимые значения общего секрета под одинаковым ключом. После обновления A получены A версии 2 и B версии 1, истории содержат соответственно две версии и одну | Проверен Secrets API. Условие о полном составе окружения гостя относится к VM-01 и SEC-05 |
| SEC-02, SEC-03 | Владелец и другой участник использовали независимые сессии. У владельца доступ есть во всех трёх режимах. У коллеги он есть только для явной области `agent`. В ответе другой компании отсутствуют и ключ, и значение A | Для SEC-02 требуется также совместная проверка секрета с исполнением от имени сотрудника F |
| SEC-04 | Условие на компанию сохраняет базовое значение и переопределение у владельца. У коллеги доступ к личному значению по-прежнему отсутствует | Проверено решение до выбора варианта |
| SEC-06, SEC-08 | Запись, чтение, список и история скрывают значения. Версии независимы | Отдельно требуются WS, отзыв права на подключение и подтверждение со стороны интеграции |
| FLW-01, FLW-02 | Шесть сценариев идентичности обычного Flow и сотрудника, включая неактивное членство | Не проверен весь жизненный цикл исполнения при отзыве |
| VM-05, VM-07, ACL-02, ACL-10 | Две независимые компании с одинаковым идентификатором графа и одинаковой Python-функцией. OpenFGA подтвердил видимость собственного объекта, отклонил видимость второго. Карточка Access Explorer каждой компании показала своё название. Три последовательных запуска A → B → A и две одновременно отправленные задачи получили пять разных ID и вернули ожидаемые значения при отправке и повторном чтении задачи A2A | Использована обычная переменная. Не проверялись параллельный режим, содержимое окружения, аудит данных модели или внешний интерфейс браузера |

Полностью закрыты SEC-01, SEC-03 и SEC-04. После первой серии оставались 19 частично проверенных и 73 ещё не запущенных условия. Далее проведена [вторая серия](flows-sandbox-02.md). Для SEC-05 и VM-01 требуется отдельное подтверждение состава входов.

Сопоставление с тестами — [новый сценарий Flows](../../../tests/flows/integration/test_sandbox_company_context.py), [матрица Secrets](../../../tests/secrets/test_api.py), [версии](../../../tests/secrets/test_api_versions.py), [OpenFGA для Flows](../../../tests/flows/unit/test_flow_authz.py), [контракт HTTP](../../../tests/flows/api/test_flow_http_authz.py), [исполнитель](../../../tests/flows/integration/test_execution_identity.py) и [Access Explorer](../../../tests/frontend/api/test_authz_explorer_api.py).

## Проверка архитектуры

Успешно завершились `scripts.gates.authz.canon`, `dual_write`, `backfill_completeness` и `model`. Модель совпала с сохранённым JSON. В тестах модели прошли 13 из 13 сценариев, 88 из 88 проверок и 3 из 3 запросов ListObjects. Для отдельных переменных остаётся самостоятельная политика области в Secrets. [План перехода к объектным правам и критерии UX](architecture.md) отделён от результатов прогона.

Проверка Ruff и Basedpyright четырёх изменённых файлов прошла без предупреждений. Общий `make lint` остановился на `repo.meaningless_names` в [тесте команд Office](../../../tests/realtime/test_office_commands.py#L151) из-за имени `_new_template_id`. Это отдельный изменённый файл рабочего дерева, к текущим правкам не относится.

## Прогон на стенде

`make test-up` успешно завершил подготовку. Общие прогоны несколько раз прерывались с `KeyboardInterrupt`. Для сохранения результатов проверка разделена на группы с системной блокировкой стенда. Повторные запуски одного и того же теста не увеличивают счётчик проверок.

| Группа | Результат | Какой контракт подтверждён |
|---|---|---|
| Secrets API, OpenFGA для Flow, HTTP, исполнитель, Access Explorer | 30 пройдено | 11 тестов Secrets, 8 проверок модели доступа к Flow, 2 HTTP, 6 идентичности и 3 Explorer |
| Функция и условие перехода в Sandbox | 1 пройден | Общая публикация и независимое состояние запуска. Для VM-02 остаётся проверка входов пользовательского инструмента |
| Code Agent | 2 пройдено | Результат опубликованного проекта, воспроизведение и привязка к ветке. Для VM-03 требуется проверка полного состава входов сборки и образа |
| [Граница компании](../../../tests/scopes/test_cross_company_isolation.py#L19) | 1 пройден | Вторая компания не получает тестовую переменную первой |
| [Flows → Sandbox](../../../tests/flows/integration/test_sandbox_company_context.py) | 1 пройден | Пять отдельных задач в двух компаниях, проверены решения OpenFGA, карточки в Explorer и повторное чтение A2A |
| [Codegen](../../../tests/capabilities/test_codegen.py) | 28 пройдено | Готовая функция, генерация с тестовым провайдером, проверка схемы, ограничение каталога и автоматических повторов |

Итого **63 разных тестовых случая**. Набор Codegen разделён на три параметризованных случая `test_task_cannot_grant_itself_tools` и 25 остальных. Ни один из этих тестов не требует передачи реального ключа в гостевую программу.

Покрытие AI-01…AI-07 и AI-09 частичное. Подтверждены отдельные свойства чистого вычисления, выбора набора методов, запрета самостоятельного расширения прав, исправления результата и прекращения автоматических попыток после обращения к шлюзу. Для полного закрытия остаются сверка решений владельца и фактических эффектов, всех получателей и категорий данных, а также смена компании в динамическом каталоге.

## Как повторить

После подготовки локального тестового стека выполнить группы по очереди из корня репозитория. Перед новым `make test-up` учитывать, что стандартная подготовка сбрасывает данные тестового стека.

```sh
make test-up
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/secrets/test_api.py tests/secrets/test_api_versions.py tests/flows/unit/test_flow_authz.py tests/flows/api/test_flow_http_authz.py tests/flows/integration/test_execution_identity.py tests/frontend/api/test_authz_explorer_api.py
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/scopes/test_cross_company_isolation.py::test_agent_scope_secret_invisible_cross_company
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/flows/integration/test_sandbox_company_context.py
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/sandbox/test_kata_publication.py::test_node_and_edge_share_publication
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/flows/integration/test_code_agent_execution.py
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/capabilities/test_codegen.py -k test_task_cannot_grant_itself_tools
uv run python -m pytest --wait-for-stack -q --tb=short --disable-warnings tests/capabilities/test_codegen.py -k 'not test_task_cannot_grant_itself_tools'
```
