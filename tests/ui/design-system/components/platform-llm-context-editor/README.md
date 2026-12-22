# Llm Context Editor

`platform-llm-context-editor` импортируется из `@platform/lib/components/llm/llm-context-editor.js`. Источник контракта: `core/frontend/static/lib/components/llm/llm-context-editor.ts`, `manifest.yaml` и `tests/frontend_core/browser/flows/llm-context-editor.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для LLM контекста редактора. Реализация строит интерфейс на `platform-field` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-llm-context-editor` для LLM контекста редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/llm/llm-context-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-llm-context-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `config`, `resolved`, `profiles`, `budgets`, `compact`, `clearable`, `display`, `gap`, `margin`, `color`.
- Внутренние состояния рендера: `_advanced`.
- DOM-события из реализации: `change`, `clear`.
- Значимые элементы шаблона: `platform-field`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Редактор проверяется при смене режима, наследовании бюджета токенов и включении rerank.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-llm-context-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/llm-context-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-llm-context-editor/playwright.spec.py -v
```
