# Mermaid Host

`platform-mermaid-host` импортируется из `@platform/lib/components/platform-mermaid-host.js`. Источник контракта: `core/frontend/static/lib/components/platform-mermaid-host.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-media-surfaces.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для диаграммы Mermaid хоста.

## Когда использовать

- Используйте `platform-mermaid-host` для диаграммы Mermaid хоста; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-mermaid-host.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-mermaid-host` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `source`, `suspended`, `compact`.
- Публичные методы: `exportSvgMarkup`.
- DOM-события из реализации: `editor-error`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- После ошибочного описания корректная схема отображается и экспортируется как SVG.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-mermaid-host');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-media-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-mermaid-host/playwright.spec.py -v
```
