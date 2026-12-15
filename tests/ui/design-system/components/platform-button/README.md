# Button

`platform-button` импортируется из `@platform/lib/components/platform-button.js`. Источник контракта: `core/frontend/static/lib/components/platform-button.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для кнопки. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-button` для кнопки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-button.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-button` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `variant`, `disabled`, `loading`, `type`, `density`, `iconOnly`, `block`, `ariaLabel`, `expandedState`, `primary`, `accent`, `secondary`, `danger`, `ghost`.
- Для действий под палец `density="touch"` задаёт минимальную высоту и размер кнопки с иконкой через `--platform-bottom-nav-tap-target`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-spinner`.

## Варианты и состояния

- `disclosure` — передайте строку `"true"` или `"false"` в `aria-expanded`, чтобы нативная кнопка сообщала состояние панели. Для обычного действия опустите этот атрибут.
- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Нативная кнопка получает `aria-label` и `aria-expanded`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-button');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-button/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-button/playwright.spec.py -v
```
