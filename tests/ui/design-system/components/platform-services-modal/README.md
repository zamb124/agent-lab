# Services Modal

`platform-services-modal` импортируется из `@platform/lib/components/platform-services-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-services-modal.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для сервисов модального окна. Реализация строит интерфейс на `platform-services-launcher` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-services-modal` для сервисов модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-services-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-services-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Реализация не объявляет собственных реактивных свойств.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-services-launcher`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Смена компании убирает системные сервисы. Escape возвращает фокус к логотипу.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-services-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-services-modal/playwright.spec.py -v
```
