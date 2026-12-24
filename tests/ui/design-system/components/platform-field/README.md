# Field

`platform-field` импортируется из `@platform/lib/components/fields/platform-field.js`. Источник контракта: `core/frontend/static/lib/components/fields/platform-field.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/control-matrix.spec.ts`, `tests/frontend_core/browser/components/fields.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для поля. Реализация строит интерфейс на `platform-field-shell` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-field` для редактирования и просмотра данных в формах, панелях и таблицах.
- Подключайте модуль `@platform/lib/components/fields/platform-field.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-field` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `type`, `value`, `mode`, `label`, `disabled`, `config`, `placeholder`, `inputType`, `ariaLabel`, `suggestions`, `hint`, `hintSummary`, `hintDetails`, `hintDocHref`, `hintDocLabel`, `pillDensity`, `pillEmbed`, `error`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `platform-field-shell`, `platform-field-string`, `platform-field-text`, `platform-field-number`, `platform-field-boolean`, `platform-field-date`, `platform-field-enum`, `platform-field-array`, `platform-field-object`, `platform-field-external-refs`, `platform-help-hint`.

## Варианты и состояния

- `default` — редактирование строки с постоянной подписью.
- `compact` — выбор статуса из `config.values`.
- На тёмной панели видеозвонка добавьте атрибут `on-media` к `platform-field`. Поле и выпадающий список сохранят тёмный фон и светлый текст в обеих темах.
- `dense` — целое число, включая ноль.
- `error` — адрес электронной почты с пояснением ошибки.
- `disabled` — ввод заблокирован. `view` показывает сохранённое логическое значение.

В режиме `mode="edit"` слушайте `change` и читайте типизированное значение из `event.detail.value`. Для строки пароля задавайте `input-type="password"`. У соседней кнопки выберите ту же плотность. Браузерный тест сверяет высоты 44, 36 и 32 пикселя при ширине 320, 390 и 1440 в обеих темах.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`, role `alert`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-field');
element.mode = 'edit';
element.label = 'Name';
element.placeholder = 'Customer';
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/control-matrix.spec.ts tests/frontend_core/browser/components/fields.spec.ts
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
```
