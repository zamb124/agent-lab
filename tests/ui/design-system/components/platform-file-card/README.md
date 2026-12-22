# File Card

`platform-file-card` импортируется из `@platform/lib/components/platform-file-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-card.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-file-card.spec.ts`.

## Назначение

Карточка показывает файл или папку в сетке. В режиме `action="preview"` она компактно показывает файл в очереди загрузки. Имя остаётся текстом, состояние и прогресс занимают строку под именем и размером.

## Когда использовать

- Для файла передавайте размер в байтах через `fileSize`, для папки задайте `itemKind="catalog"` и подпись `sizeLabel`.
- Подключайте модуль `@platform/lib/components/platform-file-card.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-card` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `action`, `fileName`, `mimeType`, `fileSize`, `sizeLabel`, `dateLabel`, `retentionLabel`, `typeLabel`, `selected`, `selectable`, `checked`, `dropTarget`, `itemKind`, `itemKey`, `indexStatus`, `indexStatusLabel`, `hintIcon`, `hintIconLabel`.
- DOM-события из реализации: `open`, `activate`, `select-toggle`, `row-dragover`, `row-dragleave`, `row-drop`.
- Значимые элементы шаблона: `platform-icon`.

## Варианты и состояния

- `default` показывает PDF с датой и размером 245 КБ.
- Слот `metadata` заменяет размер и дату под именем файла. В RAG и Flows общий список показывает здесь состояние индексации, число фрагментов и ошибку. В режиме `preview` у карточки нет реакции на нажатие вне кнопок. [Проверки списка](../../../../frontend_core/browser/flows/rag-resource-canvas.spec.ts).
- В `preview` разместите в слоте `status` пояснение и индикатор прогресса, а в `actions` — отдельную подписанную кнопку. Состояние операции и повтор принадлежат форме. [Сценарии загрузки Office](../../../../frontend_core/browser/office/document-upload.spec.ts).

Контрактные проверки:

- [Представление каталога, размер и цель перетаскивания](../../../../frontend_core/browser/components/platform-file-card.spec.ts).

## Клавиатура и доступность

Имя файла — кнопка. По умолчанию Enter или пробел отправляют `open`. В режиме `action="browse"` клик или пробел выбирают, Enter или двойной клик открывают через `activate`. Режим `action="preview"` оставляет статичное имя. Действия в слоте `actions` независимы.

[Проверка общих действий](../../../../frontend_core/browser/components/file-entry.spec.ts)

В режиме просмотра списка `selected` указывает на файл в панели сведений. Свойство `selectable` показывает системный флажок, `checked` отражает отметку для группового действия. Обработчик `select-toggle` получает ключ `detail.itemKey` и новое состояние `detail.selected`. Установка флажка не открывает файл. В режиме `preview` флажок скрыт.

## Мобильные устройства

Для грубого указателя и устройств без наведения область нажатия флажка расширяется до платформенного минимума. Если места мало, элементы шапки карточки переносятся.

## Короткий пример

```js
const element = document.createElement('platform-file-card');
element.fileName = 'Договор поставки.pdf';
element.mimeType = 'application/pdf';
element.fileSize = 250880;
element.dateLabel = '12.05.2026';
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-card.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-card/playwright.spec.py -v
```
