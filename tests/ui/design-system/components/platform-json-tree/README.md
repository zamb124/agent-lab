# Json Tree

`platform-json-tree` импортируется из `@platform/lib/components/platform-json-tree.js`. Источник контракта: `core/frontend/static/lib/components/platform-json-tree.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для JSON дерева. Контрактный тест подтверждает: renders leaf values and expands children.

## Когда использовать

- Используйте `platform-json-tree` для JSON дерева; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-json-tree.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-json-tree` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `rootPath`, `selectedPath`.
- Внутренние состояния рендера: `_expanded`, `_imageOpen`.
- DOM-события из реализации: `select`.
- Значимые элементы шаблона: `platform-icon`, `button`, `img`.

## Варианты и состояния

- `default` — `value` = `{"leaf": "hello", "nested": {"n": 1}}`, `rootPath` = `"result"`; сценарии: `render`.

Контрактные проверки:

- renders leaf values and expands children.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-pressed`, `role`, `tabindex`, `aria-label`, role `button`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-json-tree');
element["value"] = {"leaf": "hello", "nested": {"n": 1}};
element["rootPath"] = "result";
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-json-tree/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-json-tree/playwright.spec.py -v
```
