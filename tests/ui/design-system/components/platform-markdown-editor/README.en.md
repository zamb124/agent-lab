# Markdown Editor

`platform-markdown-editor` is imported from `@platform/lib/components/platform-markdown-editor.js`. Contract sources: `core/frontend/static/lib/components/platform-markdown-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-markdown-editor.spec.ts`.

## Purpose

The component provides the shared platform interface for markdown editor. The implementation renders a `platform-voice-dictation` and its related child elements.

## When to use

- Use `platform-markdown-editor` for the markdown editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-markdown-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-markdown-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `htmlValue`, `variables`, `variableCatalog`, `label`, `hint`, `placeholder`, `primaryLabel`, `readonly`, `variant`, `viewMode`, `showHeader`, `showPreview`, `showHint`, `showPrimary`, `showAttach`, `showDiscard`, `showFormatToggle`, `showFormatToolbar`, `enableVoiceDictation`, `primaryDisabled`, `enableVariables`, `variableSyntax`, `statePreview`, `statePaths`, `enableMentions`, `minHeight`, `compact`, `previewMode`, `splitMode`, `fullscreenMode`, `acceptFileDrop`, `attachments`.
- Internal render state: `_formatOpen`.
- Public methods: `getValue`, `insertTextAtCursor`, `insertMention`, `setValue`.
- DOM events emitted by the implementation: `change`, `blur`, `mention-query`, `primary`, `discard`, `attachments-change`.
- Significant rendered elements: `platform-voice-dictation`, `platform-icon`, `button`, `platform-button`, `input`, `platform-help-hint`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Reading, editing and value synchronization](../../../../frontend_core/browser/components/platform-markdown-editor.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`; this is its keyboard contract. Template accessibility is expressed through `role`, `aria-label`, `aria-selected`, role `toolbar`, role `tablist`, role `tab`.

## Mobile

The implementation contains responsive rules for `(max-width: 720px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-markdown-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-markdown-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-markdown-editor/playwright.spec.py -v
```
