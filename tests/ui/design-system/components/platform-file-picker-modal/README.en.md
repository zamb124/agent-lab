# File picker

## Purpose

`platform-file-picker-modal` lets a user select one existing Office document or upload one file through Files. For example, to set a Wiki cover, search for an image by name, choose it from the device or paste a screenshot.

## When to use

Open `platform.file_picker` when users can reuse existing documents. Import `@platform/lib/components/platform-file-picker-modal.js` and register the read and upload operations in the host application.

## When not to use

Use Office document upload for a queue of files. Use `FileDropZone` for local files when the user does not need to browse folders.

## Public contract

- `catalogsOpName`, `documentsOpName` and `searchOpName` identify the folder, document list and search operations.
- `uploadOpName` defaults to `platform/file_create`. The required `uploadSpec` string identifies the destination of a new file. Picking an existing document skips the transfer.
- Set `acceptMimePrefix` to `image/` for images, `application/vnd.sqlite3` for SQLite tables or an empty string for all types.
- Supply an `onSelect` callback. It receives `file_id`, `original_name`, `content_type`, `file_size`, `file_category` and optionally `is_public`. The host attaches the file to the object. Closing the dialog cancels an unfinished transfer.

## Variants and states

The `default` variant shows folders and documents. Switching folders clears the search query. If access fails, choose Retry to request the list again. Dropping several files prompts the user to choose one. [Browser scenarios](../../../../frontend_core/browser/components/platform-file-picker-modal.spec.ts) cover access failure, retry, selection, drop, paste and cancellation.

## Keyboard and accessibility

Tab to a folder or the upload area and press Enter or Space. The selected folder exposes `aria-pressed`. The dialog announces list loading via `status` and errors via `alert`.

## Mobile

At widths up to 767 px, folders appear above search. Tap the upload area to open the device file picker.

## Short example

This example uses the current page in the [Wiki editor](../../../../../apps/wiki/ui/pages/wiki-page-view.ts) to set a cover image.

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

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
```
