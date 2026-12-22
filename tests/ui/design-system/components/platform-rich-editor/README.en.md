# Rich Editor

`platform-rich-editor` is imported from `@platform/lib/components/platform-rich-editor.js`. Contract sources: `core/frontend/static/lib/components/platform-rich-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-rich-editor.spec.ts`.

## Purpose

The component provides the shared platform interface for rich editor. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-rich-editor` for the rich editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-rich-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-rich-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `readonly`, `placeholder`, `autofocus`, `fileUrlBase`, `mentionProvider`, `markdownParser`.
- Internal render state: `_ready`, `_slashOpen`, `_slashQuery`, `_slashAnchor`, `_bubble`, `_bubbleAnchor`, `_linkOpen`, `_linkHref`, `_highlightOpen`, `_mentionOpen`, `_mentionItems`, `_mentionAnchor`, `_handleTop`, `_handleBlockPos`, `_blockMenuAnchor`, `_inTable`, `_tableAnchor`, `_error`.
- Public methods: `insertMention`, `insertPlatformFile`, `insertImage`, `getOutline`, `scrollToPosition`.
- DOM events emitted by the implementation: `change`, `file-pick-requested`, `markdown-file-drop`.
- Significant rendered elements: `button`, `platform-icon`, `platform-popover`, `platform-menu`, `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Document outline and wrapping of long links](../../../../frontend_core/browser/components/platform-rich-editor.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`; this is its keyboard contract. Template accessibility is expressed through `aria-label`, `role`, `aria-pressed`, role `menu`, role `dialog`, role `toolbar`, role `listbox`, role `option`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-rich-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-rich-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-rich-editor/playwright.spec.py -v
```
