# Picker Card

`platform-picker-card` импортируется из `@platform/lib/components/platform-picker-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-picker-card.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-picker-card.spec.ts`.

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

- Публичные реактивные свойства: `row`, `selected`, `icon`, `iconBackground`, `title`, `subtitle`, `value`, `disabled`.
- DOM-события из реализации: `select`.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` показывает значок, название и пояснение. Выбранное значение хранит родитель.
- `preview` заменяет значок миниатюрой через `slot="preview"`. Поставьте на миниатюру `inert` и `aria-hidden="true"`, чтобы фокус оставался на карточке.
- `action` добавляет отдельную кнопку через `slot="action"`. Фон значка задаёт токен в `iconBackground`. Для собственного содержимого значка есть `slot="icon"`.

## Клавиатура и доступность

Enter или пробел отправляют одно событие `select` с `detail.value`. Заблокированная карточка пропускается при обходе и скрывает дополнительную кнопку. У кнопки собственный фокус, она не меняет выделение карточки.

## Мобильные устройства

Импортируйте `pickerGridStyles` из модуля компонента. Базовый класс `.picker-grid` подходит для выбора. Добавьте `.picker-grid--catalog` для больших списков или `.picker-grid--compact` для коротких вариантов. Количество колонок зависит от доступной ширины.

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
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-picker-card.spec.ts
uv run pytest tests/ui/design-system/components/platform-picker-card/playwright.spec.py -v
```
