# Onlyoffice Host

`platform-onlyoffice-host` импортируется из `@platform/lib/components/platform-onlyoffice-host.js`. Источник контракта: `core/frontend/static/lib/components/platform-onlyoffice-host.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для OnlyOffice хоста.

## Когда использовать

- Используйте `platform-onlyoffice-host` для OnlyOffice хоста; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-onlyoffice-host.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-onlyoffice-host` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `config`, `fileId`, `suspended`, `display`, `flex`, `width`, `height`, `position`, `background`, `overflow`, `inset`, `gap`, `padding`, `transition`, `animation`, `content`, `opacity`.
- Внутренние состояния рендера: `_initializing`.
- DOM-события из реализации: `editor-error`, `document-state`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Проверяется в составе просмотрщика с имитацией DocsAPI. Тест ждёт настройки iframe и проверяет синхронизацию при закрытии.

## Клавиатура и доступность

Реализация не сопоставляет `KeyboardEvent.key` с конкретными клавишами. Доступность в шаблоне закреплена через `role`, `aria-live`, role `status`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-onlyoffice-host');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts
uv run pytest tests/ui/design-system/components/platform-onlyoffice-host/playwright.spec.py -v
```
