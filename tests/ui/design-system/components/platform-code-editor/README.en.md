# Code Editor

`platform-code-editor` is imported from `@platform/lib/components/platform-code-editor.js`. Contract sources: `core/frontend/static/lib/components/platform-code-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/flows/code-editor-scroll.spec.ts`.

## Purpose

The component provides the shared platform interface for code editor.

## When to use

- Use `platform-code-editor` for the code editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-code-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-code-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `language`, `readonly`, `showToolbar`, `fillParent`, `lineWrapping`, `minHeight`, `extensionsFactory`.
- Public methods: `insertAtCursor`.
- DOM events emitted by the implementation: `save`, `change`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- CodeMirror background and line gutters are checked alongside other editors when switching themes.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-code-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/code-editor-scroll.spec.ts
uv run pytest tests/ui/design-system/components/platform-code-editor/playwright.spec.py -v
```
