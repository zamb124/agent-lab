# Выбор файла

## Назначение

`platform-file-picker-modal` позволяет выбрать один доступный документ из Office или загрузить файл через Files. Например, для обложки страницы Wiki можно найти готовую картинку по имени, выбрать её на устройстве или вставить скриншот из буфера обмена.

## Когда использовать

Откройте `platform.file_picker`, если пользователь может повторно использовать имеющийся документ. Подключите `@platform/lib/components/platform-file-picker-modal.js` и зарегистрируйте операции чтения и загрузки в приложении.

## Когда не использовать

Для очереди из нескольких файлов используйте загрузку документов Office. Для переноса локального файла без просмотра папок подходит `FileDropZone`.

## Публичный контракт

- `catalogsOpName`, `documentsOpName` и `searchOpName` задают операции получения папок, списка документов и поиска.
- `uploadOpName` по умолчанию равен `platform/file_create`. Обязательная строка `uploadSpec` задаёт назначение нового файла. Выбор существующего документа обходится без загрузки.
- `acceptMimePrefix` принимает `image/` для картинок, `application/vnd.sqlite3` для таблиц SQLite или пустую строку для всех типов.
- Передайте функцию `onSelect`. При выборе она получит `file_id`, `original_name`, `content_type`, `file_size`, `file_category` и при наличии `is_public`. Приложение само привязывает файл к объекту. Закрытие окна отменяет незавершённую передачу.

## Варианты и состояния

Вариант `default` показывает папки и файлы. Поиск работает по документам. При выборе другой папки запрос поиска очищается. После отказа в доступе нажмите «Повторить», чтобы снова запросить список. При переносе нескольких файлов окно просит выбрать один. [Браузерные сценарии](../../../../frontend_core/browser/components/platform-file-picker-modal.spec.ts) проверяют отказ, повтор, выбор, перенос, вставку и отмену.

## Клавиатура и доступность

Перейдите к папке или области загрузки клавишей Tab и нажмите Enter или пробел. Выбранная папка отмечена `aria-pressed`. Загрузка списка объявляется через `status`, ошибка через `alert`.

## Мобильные устройства

При ширине до 767 px включительно папки располагаются над поиском. Коснитесь области загрузки, чтобы открыть системный выбор файлов.

## Короткий пример

Вызов из [редактора Wiki](../../../../../apps/wiki/ui/pages/wiki-page-view.ts) для обложки страницы использует её текущий контекст.

```ts
this.openModal('platform.file_picker', {
    acceptMimePrefix: 'image/',
    uploadOpName: 'platform/file_create',
    uploadSpec: this._wikiFileCreateSpec({ purpose: 'wiki_cover' }),
    catalogsOpName: 'office/catalogs_list',
    documentsOpName: 'office/documents_list',
    searchOpName: 'office/documents_search',
    onSelect: (file: WikiFileItem) => { void this._applyCover(file); },
});
```

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
```
