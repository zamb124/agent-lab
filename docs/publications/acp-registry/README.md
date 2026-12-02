# ACP Registry

- Волна: 1
- Статус: pull request открыт
- Куда: https://github.com/agentclientprotocol/registry
- Дата отправки: 2026-11-30
- Номер заявления: 823
- URL карточки: https://github.com/agentclientprotocol/registry/pull/823

Бесплатный pull request. Юрлицо не нужно. Реестр не принимает установщики, поэтому в карточке сырые архивы релиза `agent-v0.1.5`: внутри один файл `linnex-agent` или `linnex-agent.exe`. Без аргументов бинарь говорит ACP по stdin. Проверенный darwin-aarch64 бинарь версии 0.1.5 возвращает метод входа `browser`.

В репозитории сейчас версия 0.2.0, опубликованный релиз — 0.1.5. В реестр ушёл опубликованный релиз.

## Шаги

1. [x] Команда запуска — бинарь из релиза, без `npx` и `uvx`.
2. [x] `linnex-agent/agent.json` и иконка 16×16 в `currentColor`.
3. [x] Открыть pull request: https://github.com/agentclientprotocol/registry/pull/823.
4. [ ] Дождаться зелёного CI, в том числе проверки `authMethods` на linux-x86_64, и записать URL карточки в опубликованном реестре.
