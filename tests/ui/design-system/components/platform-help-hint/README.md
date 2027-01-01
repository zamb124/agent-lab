# Help Hint

`platform-help-hint` импортируется из `@platform/lib/components/platform-help-hint.js`. Источник контракта: `core/frontend/static/lib/components/platform-help-hint.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-help-hint.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для справки подсказки. Реализация строит интерфейс на `a` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-help-hint` для справки подсказки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-help-hint.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-help-hint` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `text`, `summary`, `details`, `docHref`, `docLabel`, `label`, `strategy`, `placement`, `size`, `wide`, `fill`.
- С атрибутом `dismiss-on-click` подсказка закрывается сразу при нажатии на вложенную кнопку команды. Фокус и наведение по-прежнему открывают подсказку.
- Внутренние состояния рендера: `_open`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `a`, `button`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-help-hint.spec.ts`](../../../../frontend_core/browser/components/platform-help-hint.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `tabindex`, `aria-label`, `aria-modal`, `aria-expanded`, `aria-describedby`, `role`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-help-hint');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-help-hint.spec.ts
uv run pytest tests/ui/design-system/components/platform-help-hint/playwright.spec.py -v
```
