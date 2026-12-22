# Mail HTML Body

`platform-mail-html-body` импортируется из `@platform/lib/components/platform-mail-html-body.js`. Источник контракта: `core/frontend/static/lib/components/platform-mail-html-body.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-mail-html-body.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для почты HTML тела. Реализация строит интерфейс на `platform-button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-mail-html-body` для почты HTML тела; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-mail-html-body.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-mail-html-body` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `html`, `text`, `cidMap`.
- Внутренние состояния рендера: `_remoteUnlocked`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Изоляция HTML-письма, изображения и содержимое iframe](../../../../frontend_core/browser/components/platform-mail-html-body.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-mail-html-body');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-mail-html-body.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-html-body/playwright.spec.py -v
```
