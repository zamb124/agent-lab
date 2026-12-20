# Switch

`platform-switch` импортируется из `@platform/lib/components/platform-switch.js`. Источник контракта: `core/frontend/static/lib/components/platform-switch.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для переключателя. Контрактный тест подтверждает: переключается по нажатию и отдаёт новое значение.

## Когда использовать

- Используйте `platform-switch` для переключателя; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-switch.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-switch` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `checked`, `disabled`, `label`, `ariaLabel`, `size`.
- Публичные методы: `toggle`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Дорожка и подпись входят в одну нативную кнопку. Пробел и клик по подписи вызывают по одному `change`. Заблокированный переключатель не реагирует на обе цели.
- Возврат подтверждённого `checked` сохраняет фокус и не отправляет повторный `change`.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-checked`, role `switch`.

## Мобильные устройства

При грубом указателе или без наведения кнопка занимает минимум 48 × 48 CSS px. Дорожка остаётся 44 × 26 или 36 × 20 при `size="sm"`.

## Короткий пример

```js
const element = document.createElement('platform-switch');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-switch/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-switch/playwright.spec.py -v
```
