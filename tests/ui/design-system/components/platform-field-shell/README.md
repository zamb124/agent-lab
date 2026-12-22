# Field Shell

`platform-field-shell` импортируется из `@platform/lib/components/fields/platform-field-shell.js`. Источник контракта: `core/frontend/static/lib/components/fields/platform-field-shell.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/fields.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для поля оболочки. Реализация строит интерфейс на `platform-help-hint` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-field-shell` для поля оболочки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/fields/platform-field-shell.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-field-shell` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `label`, `density`, `embed`, `editable`, `disabled`, `multiline`, `fill`, `error`, `hint`, `hintSummary`, `hintDetails`, `hintDocHref`, `hintDocLabel`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-help-hint`.

## Варианты и состояния

- `default` — `label` = `"Field label"`, `editable` = `true`; сценарии: `render`.
- `compact` — `label` = `"Field label"`, `density` = `"compact"`, `editable` = `true`; сценарии: `render`.
- `error` — `label` = `"Field label"`, `error` = `"Validation error"`, `editable` = `true`; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`fields.spec.ts`](../../../../frontend_core/browser/components/fields.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-label`, `aria-hidden`, `role`, role `alert`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-field-shell');
element["label"] = "Field label";
element["editable"] = true;
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/fields.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-shell/playwright.spec.py -v
```
