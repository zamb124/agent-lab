# Work Item Detail

`platform-work-item-detail` импортируется из `@platform/lib/components/platform-work-item-detail.js`. Источник контракта: `core/frontend/static/lib/components/platform-work-item-detail.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-task-surfaces.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для рабочей задачи деталей. Реализация строит интерфейс на `platform-spinner` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-work-item-detail` для рабочей задачи деталей; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-work-item-detail.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-work-item-detail` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Реализация не объявляет собственных реактивных свойств.
- DOM-события из реализации: `work-item-changed`, `open-networkle-entity`, `close-requested`.
- Значимые элементы шаблона: `platform-spinner`, `platform-field`, `button`, `platform-icon`, `platform-markdown-editor`, `platform-file-attachments`, `platform-button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- После подтверждения перемещения следующий серверный статус заменяет сохранённый снимок.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-label`, role `status`, role `alert`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-work-item-detail');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-detail/playwright.spec.py -v
```
