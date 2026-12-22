# Command Palette

`platform-command-palette` is imported from `@platform/lib/components/platform-command-palette.js`. Contract sources: `core/frontend/static/lib/components/platform-command-palette.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-command-palette.spec.ts`.

## Purpose

The component provides the shared platform interface for command palette. The implementation renders a `platform-command-palette` and its related child elements.

## When to use

- Use `platform-command-palette` for the command palette interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-command-palette.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-command-palette` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `open`, `placeholder`, `provider`.
- Internal render state: `_query`, `_items`, `_activeIndex`, `_loading`.
- DOM events emitted by the implementation: `palette-close`, `palette-select`.
- Significant rendered elements: `platform-command-palette`, `platform-icon`, `input`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-command-palette.spec.ts`](../../../../frontend_core/browser/components/platform-command-palette.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`, `ArrowDown`, `ArrowUp`; this is its keyboard contract. Template accessibility is expressed through `role`, `aria-modal`, `aria-expanded`, `aria-controls`, `aria-selected`, role `dialog`, role `combobox`, role `listbox`, role `option`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-command-palette');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-command-palette.spec.ts
uv run pytest tests/ui/design-system/components/platform-command-palette/playwright.spec.py -v
```
