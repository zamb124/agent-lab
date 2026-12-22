# Hover Card

`platform-hover-card` импортируется из `@platform/lib/components/platform-hover-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-hover-card.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-task-surfaces.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для наведения карточки. Реализация строит интерфейс на `platform-hover-card` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-hover-card` для наведения карточки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-hover-card.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-hover-card` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `open`, `anchor`, `placement`, `width`.
- DOM-события из реализации: `hover-card-enter`, `hover-card-leave`, `hover-card-dismiss`.
- Значимые элементы шаблона: `platform-hover-card`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Переход фокуса с бейджа на действие удерживает карточку. Escape закрывает её и возвращает фокус.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`, role `tooltip`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-hover-card');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-hover-card/playwright.spec.py -v
```
