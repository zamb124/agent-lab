# File Attachments

`platform-file-attachments` импортируется из `@platform/lib/components/platform-file-attachments.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-attachments.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для файла вложений. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-file-attachments` для файла вложений; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-file-attachments.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-attachments` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `files`, `readonly`, `uploadOpName`, `uploadSpec`, `openSource`, `layout`, `compact`.
- Внутренние состояния рендера: `_pending`, `_retry`.
- DOM-события из реализации: `files-change`.
- Значимые элементы шаблона: `platform-icon`, `platform-button`, `input`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- При отказе первый файл остаётся на месте. Повтор загружает только неудачный файл. Смена спецификации, переход в режим чтения и отключение компонента отменяют запрос.

## Клавиатура и доступность

Открытие и удаление доступны как отдельные кнопки с именем файла. Ошибку объявляет `role="alert"`. Пока идёт запрос, повторное добавление заблокировано.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-file-attachments');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-attachments/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-attachments/playwright.spec.py -v
```
