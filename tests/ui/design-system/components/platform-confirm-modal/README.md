# Confirm Modal

`platform-confirm-modal` импортируется из `@platform/lib/components/platform-confirm-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-confirm-modal.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для подтверждения модального окна. Контрактный тест подтверждает: prompt mode renders platform-field and resolves input value.

## Когда использовать

- Используйте `platform-confirm-modal` для подтверждения модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-confirm-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-confirm-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `title`, `subtitle`, `message`, `variant`, `confirmText`, `cancelText`, `confirmVariant`, `extraText`, `extraVariant`, `hideCancel`, `inputLabel`, `inputValue`, `inputPlaceholder`.
- Публичные методы: `waitForConfirm`.
- DOM-события из реализации: `cancel`, `confirm`, `extra`.
- Значимые элементы шаблона: `platform-icon`, `button`, `platform-field`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.
- `prompt` — `inputLabel` = `"platform:common.value"`, `inputPlaceholder` = `"https://"`; сценарии: `render`.

Контрактные проверки:

- prompt mode renders platform-field and resolves input value.
- prompt cancel resolves undefined.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-hidden`, `role`, `aria-modal`, `aria-labelledby`, `tabindex`, role `dialog`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-confirm-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-confirm-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-confirm-modal/playwright.spec.py -v
```
