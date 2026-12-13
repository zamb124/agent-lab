# Agent Plan

`platform-agent-plan` импортируется из `@platform/lib/components/platform-agent-plan.js`. Источник контракта: `core/frontend/static/lib/components/platform-agent-plan.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для плана агента плана. Реализация строит интерфейс на `platform-agent-plan` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-agent-plan` для плана агента плана; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-agent-plan.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-agent-plan` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `plan`, `compact`, `readonly`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-agent-plan`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`, `aria-label`, `aria-hidden`, role `list`, role `listitem`.

## Мобильные устройства

В реализации есть responsive-правила: `(prefers-reduced-motion: reduce)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-agent-plan');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-agent-plan/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-agent-plan/playwright.spec.py -v
```
