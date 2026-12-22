# Deployment Version

`platform-deployment-version` импортируется из `@platform/lib/components/platform-deployment-version.js`. Источник контракта: `core/frontend/static/lib/components/platform-deployment-version.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-media-surfaces.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для развёртывания версии.

## Когда использовать

- Используйте `platform-deployment-version` для развёртывания версии; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-deployment-version.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-deployment-version` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `baseUrl`, `footer`.
- Реализация не отправляет собственных DOM-событий.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Длинный номер сборки полностью виден в узкой колонке без наведения.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-deployment-version');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-media-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-deployment-version/playwright.spec.py -v
```
