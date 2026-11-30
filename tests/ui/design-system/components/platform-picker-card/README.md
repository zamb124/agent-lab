# Picker Card

`platform-picker-card` импортируется из `@platform/lib/components/platform-picker-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-picker-card.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для выбора карточки. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-picker-card` для выбора карточки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-picker-card.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-picker-card` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `selected`, `icon`, `title`, `subtitle`, `value`, `disabled`.
- DOM-события из реализации: `select`.
- Значимые элементы шаблона: `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `tabindex`, `role`, `aria-pressed`, `aria-disabled`, role `button`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-picker-card');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-picker-card/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-picker-card/playwright.spec.py -v
```
