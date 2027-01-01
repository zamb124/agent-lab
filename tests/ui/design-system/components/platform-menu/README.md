# Menu

`platform-menu` импортируется из `@platform/lib/components/platform-menu.js`. Источник контракта: `core/frontend/static/lib/components/platform-menu.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-menu.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для меню. Реализация строит интерфейс на `platform-popover` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-menu` для меню; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-menu.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-menu` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `items`, `ariaLabel`, `compact`, `radio`. В режиме `radio` пункт получает роль `menuitemradio`, а `selected` задаёт `aria-checked`. Вторая строка `description` помогает различать одинаковые названия.
- Внутренние состояния рендера: `_activeIndex`.
- Публичные методы: `focusFirstItem`.
- DOM-события из реализации: `menu-select`.
- Значимые элементы шаблона: `platform-popover`, `platform-menu`, `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-menu.spec.ts`](../../../../frontend_core/browser/components/platform-menu.spec.ts).

## Клавиатура и доступность

Свойство `colored` у пункта сохраняет цвета значка. Если у пункта есть подпись, значок скрыт от экранной читалки, чтобы заголовок SVG не попадал в название команды.

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, `ArrowDown`, `ArrowUp`, `Home`, `End`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `aria-label`, `tabindex`, `aria-disabled`, role `menu`, role `presentation`, role `separator`, role `menuitem`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-menu');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-menu.spec.ts
uv run pytest tests/ui/design-system/components/platform-menu/playwright.spec.py -v
```
