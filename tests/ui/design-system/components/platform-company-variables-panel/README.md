# Company Variables Panel

`platform-company-variables-panel` импортируется из `@platform/lib/components/variables/platform-company-variables-panel.js`. Источник контракта: `core/frontend/static/lib/components/variables/platform-company-variables-panel.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для компании переменных панели. Реализация строит интерфейс на `platform-button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-company-variables-panel` для компании переменных панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/variables/platform-company-variables-panel.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-company-variables-panel` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `compact`, `showHelp`.
- Внутренние состояния рендера: `_historyKey`, `_historyItems`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-button`, `platform-icon`, `platform-spinner`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Секрет скрыт, а при перестановке строк действие остаётся привязано к ключу.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-company-variables-panel');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-company-variables-panel/playwright.spec.py -v
```
