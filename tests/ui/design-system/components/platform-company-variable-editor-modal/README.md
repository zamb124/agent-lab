# Company Variable Editor Modal

`platform-company-variable-editor-modal` импортируется из `@platform/lib/components/variables/platform-company-variable-editor-modal.js`. Источник контракта: `core/frontend/static/lib/components/variables/platform-company-variable-editor-modal.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для компании переменной редактора модального окна. Реализация строит интерфейс на `platform-field` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-company-variable-editor-modal` для компании переменной редактора модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/variables/platform-company-variable-editor-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-company-variable-editor-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `variableKey`.
- Внутренние состояния рендера: `_key`, `_title`, `_description`, `_order`, `_groups`, `_public`, `_secret`, `_sharedForExecution`, `_payload`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-field`, `platform-variable-value-editor`, `platform-variable-scopes-editor`, `platform-variable-secret-policy`, `platform-variable-resolve-preview`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Отказ записи оставляет черновик открытым. Повторное сохранение во время запроса заблокировано.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-company-variable-editor-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-company-variable-editor-modal/playwright.spec.py -v
```
