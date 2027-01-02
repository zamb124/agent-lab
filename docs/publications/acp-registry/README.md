# Linnex Agent в ACP Registry

[Заявка №823](https://github.com/agentclientprotocol/registry/pull/823) открыта 30 ноября 2026 года. [Редакция от 21 декабря](https://github.com/zamb124/registry/commit/ef8543f75dc21c62344a620e13df87dbb231aa6e) содержала версию 0.4.0. [Обновление от 31 декабря](https://github.com/zamb124/registry/commit/ff991e824e92e8eec9a87fecbcec42c7d6bb9c27) переводит ту же заявку на 0.6.4. Перед повторной подачей проверь эту заявку и [сам реестр](https://github.com/agentclientprotocol/registry).

2 января 2027 года PR по-прежнему открыт, у Build Registry статус action_required. В четырёх открытых индексах ниже Linnex пока нет. Уведомление из стороннего проекта не подтверждает включение в официальный каталог. Повторный комментарий не отправляли.

1 января 2027 года у №823 статус OPEN и BLOCKED. [Build Registry](https://github.com/agentclientprotocol/registry/actions/runs/53033355346) для текущего коммита требует действия сопровождающего. В 10:47 UTC оставили [один комментарий](https://github.com/agentclientprotocol/registry/pull/823#issuecomment-8279238351) с просьбой проверить 0.6.4 и разрешить запуск либо назвать необходимые правки. На момент проверки ответа и ревью нет. Другие причины блокировки неизвестны.

Проверены [основной индекс](https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json), [JetBrains](https://cdn.agentclientprotocol.com/registry/v1/latest/registry-for-jetbrains.json), [Preview](https://cdn.agentclientprotocol.com/registry/v1/latest/registry-for-jetbrains-preview.json) и [Air](https://cdn.agentclientprotocol.com/registry/v1/latest/registry-for-jetbrains-air.json). Все четыре вернули JSON без Linnex. [Архивы агента](https://github.com/zamb124/linnex-plugins/releases/tag/acp-v0.6.4) доступны. 11 января сверить ответ и индексы без повторной подачи.

[Дистрибутив 0.6.4](https://github.com/zamb124/linnex-plugins/releases/tag/acp-v0.6.4) содержит пять архивов из одного релиза Desktop. Один универсальный бинарник покрывает обе архитектуры macOS. Для Linux и Windows есть отдельные архивы x86-64 и ARM64. Все ссылки в манифесте публичны и закреплены по SHA-256.

Проверены схема реестра, анонимное скачивание и совпадение всех архивов. На macOS проверены подпись и ответ `initialize` с методом `browser` на ARM64 и x86-64. Для Linux и Windows обеих архитектур проверены заголовки ELF и PE. Нативный запуск 0.6.4 на этих ОС ещё не проверен.

История проверки 0.4.0. На Linux x86-64 версия 0.4.0 в режиме без графического сеанса вернула метод `browser` при настройке отдельного хранилища. Без D-Bus и хранилища запуск 0.4.0 заканчивается ошибкой. Для Windows и Linux ARM64 проверены заголовки исполняемых файлов. Интерактивный вход и первая сессия на этих ОС остаются отдельной проверкой.

Порядок следующего выпуска приведён в [инструкции распространения](../../../.cursor/skills/agent-distribution/SKILL.md).
