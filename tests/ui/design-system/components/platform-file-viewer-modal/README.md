# File Viewer Modal

`platform-file-viewer-modal` импортируется из `@platform/lib/components/platform-file-viewer-modal.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-viewer-modal.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts`.

## Назначение

Открывает файл поверх текущей страницы. Можно свернуть окно и продолжить работу со списком или чатом. Тип содержимого определяет конфигурация Files.

## Когда использовать

Для вложений из чата, заметки или карточки NetWorkle вызывайте `this.openFile(file)`. Платформа запросит конфигурацию и откроет окно через стек модалок.

## Когда не использовать

Для отдельного маршрута редактора встраивайте `platform-document-viewer-host`. Страница Office и это окно используют общий `DocumentViewMode`.

## Публичный контракт

- `fileId` и `file` указывают файл, `config` задаёт способ показа, `minimized` переключает вид окна.
- Кнопка скачивания зависит от доступности ссылки и типа содержимого. В свёрнутом окне остаются команды файла и восстановления.
- Режимы HTML и Markdown задаёт `platform-segmented-control`. Смена режима сохраняет тот же документ. При открытии другого файла применяется его исходный режим.

## Варианты и состояния

В варианте `default` окно открыто. [Браузерные сценарии](../../../../frontend_core/browser/components/platform-file-viewer-modal.spec.ts) проверяют переключение на код, сворачивание, перетаскивание, возврат и одновременное открытие двух документов.

## Клавиатура и доступность

У кнопок панели есть доступные имена. Enter и пробел активируют команды. Стрелки меняют выбор внутри группы, выбранный режим отмечен `aria-pressed`. Свёрнутое окно освобождает ввод для основной страницы.

## Мобильные устройства

До 640 пикселей панель с переключателем занимает две строки или больше. Под неё отводится фактическая высота. На сенсорном экране у каждой команды есть минимум 48 × 48 CSS-пикселей.

## Короткий пример

```js
this.openFile(file, { source: 'networkle' });
```

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
```
