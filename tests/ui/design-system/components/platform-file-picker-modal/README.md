# File Picker Modal

`platform-file-picker-modal` импортируется из `@platform/lib/components/platform-file-picker-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-picker-modal.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для файла выбора модального окна. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-file-picker-modal` для файла выбора модального окна; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-file-picker-modal.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-picker-modal` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Реализация не объявляет собственных реактивных свойств.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-field`, `platform-button`, `platform-icon`, `platform-file-card`, `input`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-file-picker-modal.spec.ts`](../../../../frontend_core/browser/components/platform-file-picker-modal.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`, `role`, role `alert`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-file-picker-modal');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
```
