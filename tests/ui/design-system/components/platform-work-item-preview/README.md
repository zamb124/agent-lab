# Work Item Preview

`platform-work-item-preview` импортируется из `@platform/lib/components/platform-work-item-preview.js`. Источник контракта: `core/frontend/static/lib/components/platform-work-item-preview.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для рабочей задачи предпросмотра. Реализация строит интерфейс на `platform-user-chip` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-work-item-preview` для рабочей задачи предпросмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-work-item-preview.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-work-item-preview` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `previewOpen`, `workItemId`, `item`, `anchorRect`.
- Внутренние состояния рендера: `_loadedItem`.
- DOM-события из реализации: `open`, `preview-enter`, `preview-leave`.
- Значимые элементы шаблона: `platform-user-chip`, `button`, `platform-icon`, `platform-spinner`, `platform-hover-card`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-work-item-preview');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-preview/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-preview/playwright.spec.py -v
```
