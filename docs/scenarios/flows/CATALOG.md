# Магазин «Зелёный сад» в сценариях Flows

В примере покупатель обращается к помощнику интернет-магазина садовых товаров.
Агент отвечает сам или передаёт вопрос в очередь поддержки. Оператор работает с задачей в Worktracker.

Имена агентов, очередей и файлов задают константы `GREEN_GARDEN_*` в
[общих данных сценариев](../../../tests/ui/e2e/flows_e2e_helpers.py).
Разделы портала и порядок уроков определяет [таксономия](../taxonomy.yaml).

## 4a. Передача вопроса оператору

Номера A относятся к [сценариям Flows](../../../tests/ui/e2e/test_flows_hitl.py),
номера B — к [сценариям Worktracker](../../../tests/ui/e2e/test_worktracker_operators.py).

| Сценарий | Инструкция |
|---|---|
| A1 | [Передаём сложный случай оператору](../flows/nodes/escalate-to-operator/README.md) |
| A2 | [Агент сам зовёт оператора](../flows/nodes/agent-decides-to-escalate/README.md) |
| A3 | [Что видит покупатель, пока ждёт оператора](../flows/execution/customer-waits-for-operator/README.md) |
| A4 | [Агент ставит фоновую задачу команде](../flows/nodes/agent-logs-background-task/README.md) |
| A5 | [Смотрим передачу оператору в истории выполнения](../flows/execution/trace-operator-handoff/README.md) |
| B1 | [Готовим очередь поддержки для агента](../worktracker/operators/setup-operator-queue/README.md) |
| B2 | [Оператор берёт задачу и отвечает один раз](../worktracker/operators/operator-inbox-single-reply/README.md) |
| B3 | [Оператор ведёт живой диалог с покупателем](../worktracker/operators/operator-takeover-dialog/README.md) |
| B4 | [Маршрутизация и переназначение задач](../worktracker/operators/route-and-reassign-tasks/README.md) |
| B5 | [Ведём задачи на доске](../worktracker/operators/track-work-on-board/README.md) |
| B6 | [Мои задачи: всё, что назначено мне](../worktracker/general/my-tasks/README.md) |
