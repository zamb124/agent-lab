# Mail Modal

`platform-mail-modal` is imported from `@platform/lib/components/platform-mail-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-mail-modal.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for mail modal. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-mail-modal` for the mail modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-mail-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-mail-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `openSettings`.
- Internal render state: `_adminDraft`, `_createLocalPart`, `_createUserId`, `_assignDrafts`, `_mobilePane`, `_composeOpen`, `_composeExpanded`, `_composePos`, `_composeSize`, `_composeDragging`, `_composeResizing`, `_listQuery`, `_quickReplyText`, `_expandedThreadIds`, `_createKind`, `_memberDraftUserId`, `_personalPreset`, `_personalDraft`, `_dragFolderIndex`, `_folderInsertIndex`, `_editingMailboxBindingId`, `_editDraft`, `_cidMaps`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-icon`, `button`, `platform-field`, `platform-button`, `platform-file-attachments`, `platform-mail-html-body`, `platform-mail-calendar-rail`, `platform-spinner`, `input`, `platform-markdown-editor`, `platform-palette-color-picker`, `platform-user-chip`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, ` `; this is its keyboard contract. Template accessibility is expressed through `aria-expanded`, `role`, `aria-label`, `aria-busy`, `aria-hidden`, `tabindex`, `aria-orientation`, role `status`, role `button`, role `separator`.

## Mobile

The implementation contains responsive rules for `(max-width: 768px)`, `(max-width: 640px)`, `(max-width: 767px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-mail-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-mail-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-mail-modal/playwright.spec.py -v
```
