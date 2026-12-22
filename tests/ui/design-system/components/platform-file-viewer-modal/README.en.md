# File Viewer Modal

`platform-file-viewer-modal` is imported from `@platform/lib/components/platform-file-viewer-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-file-viewer-modal.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts`.

## Purpose

Opens a file over the current page. Minimize the viewer to continue working in the list or conversation. Files supplies the configuration for the document type.

## When to use

Call `this.openFile(file)` for attachments in a conversation, note or NetWorkle card. The platform resolves the configuration and opens the viewer through the modal stack.

## When not to use

For a dedicated editor route, embed `platform-document-viewer-host`. The Office page and this viewer share `DocumentViewMode`.

## Public contract

- `fileId` and `file` identify the file. `config` determines the presentation and `minimized` switches the window state.
- Download availability depends on the file type and its URL. A minimized window retains file actions and a restore command.
- `platform-segmented-control` switches between preview and source for HTML and Markdown. A different file opens in its own initial mode.

## Variants and states

The `default` variant opens the modal. [Browser scenarios](../../../../frontend_core/browser/components/platform-file-viewer-modal.spec.ts) cover source mode, minimizing, dragging, restoring and opening two documents at once.

## Keyboard and accessibility

Header buttons have accessible names. Enter and Space activate commands. Arrow keys change the selection within the group. The selected mode exposes `aria-pressed`. Minimizing returns input to the page.

## Mobile

At widths up to 640 pixels the header with a mode switch uses two or more rows. The document starts below the measured header. Touch targets are at least 48 × 48 CSS pixels.

## Short example

```js
this.openFile(file, { source: 'networkle' });
```

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-file-viewer-modal.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
```
