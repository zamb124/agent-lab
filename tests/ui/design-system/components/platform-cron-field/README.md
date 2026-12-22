# Cron Field

`platform-cron-field` импортируется из `@platform/lib/components/platform-cron-field.js`. Источник контракта: `core/frontend/static/lib/components/platform-cron-field.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-cron-field.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для расписания cron поля. Реализация строит интерфейс на `platform-field-shell` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-cron-field` для расписания cron поля; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-cron-field.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-cron-field` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `label`, `name`, `error`, `disabled`, `placeholder`.
- Внутренние состояния рендера: `_selectId`, `_customText`.
- DOM-события из реализации: `input`, `change`.
- Значимые элементы шаблона: `platform-field-shell`, `select`, `input`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-cron-field.spec.ts`](../../../../frontend_core/browser/components/platform-cron-field.spec.ts).

## Клавиатура и доступность

Собственного обработчика клавиш нет; ввод и фокус опираются на нативный `<input>`. Дополнительные сочетания реализация не объявляет. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-cron-field');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-cron-field.spec.ts
uv run pytest tests/ui/design-system/components/platform-cron-field/playwright.spec.py -v
```
