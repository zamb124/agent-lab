# Variables Panel

`platform-variables-panel` импортируется из `@platform/lib/components/platform-variables-panel.js`. Источник контракта: `core/frontend/static/lib/components/platform-variables-panel.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для переменных панели. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-variables-panel` для переменных панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-variables-panel.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-variables-panel` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `variables`, `readonly`, `compact`, `sectionTitle`.
- DOM-события из реализации: `variables-change`.
- Значимые элементы шаблона: `button`, `platform-icon`, `platform-field`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- При добавлении соседней строки черновик следует за ключом. В режиме чтения секрет скрыт.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-pressed`, `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-variables-panel');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variables-panel/playwright.spec.py -v
```
