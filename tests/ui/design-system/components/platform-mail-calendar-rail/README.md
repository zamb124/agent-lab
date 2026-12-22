# Mail Calendar Rail

`platform-mail-calendar-rail` импортируется из `@platform/lib/components/platform-mail-calendar-rail.js`. Источник контракта: `core/frontend/static/lib/components/platform-mail-calendar-rail.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-mail-navigation.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для почты календаря панели. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-mail-calendar-rail` для почты календаря панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-mail-calendar-rail.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-mail-calendar-rail` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `surface`, `showSettings`.
- DOM-события из реализации: `settings-click`.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- На узком экране виден текущий раздел. Повторный выбор не открывает второе окно.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-hidden`, `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-mail-calendar-rail');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-mail-navigation.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-calendar-rail/playwright.spec.py -v
```
