# Schema Editor

`platform-schema-editor` is imported from `@platform/lib/components/schema/platform-schema-editor.js`. Contract sources: `core/frontend/static/lib/components/schema/platform-schema-editor.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-schema-editor.spec.ts`.

## Purpose

The component provides the shared platform interface for schema editor. The implementation renders a `platform-icon` and its related child elements.

## When to use

- Use `platform-schema-editor` for the schema editor interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/schema/platform-schema-editor.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-schema-editor` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `mode`, `defaultMode`, `readonly`, `fillParent`, `showPreview`, `minHeight`, `display`, `gap`, `flex`, `height`, `padding`, `border`, `background`, `color`, `overflow`, `type`, `properties`, `required`, `uiType`.
- Internal render state: `_internalMode`, `_rows`, `_rest`, `_advanced`, `_advancedReasons`, `_jsonText`, `_jsonInvalid`, `_jsonError`, `_formError`, `_syncToken`.
- DOM events emitted by the implementation: `mode-change`, `schema-change`.
- Significant rendered elements: `platform-icon`, `platform-button`, `platform-schema-parameter-card`, `platform-json-editor`, `platform-segmented-control`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- [Adding parameters and handling complex schemas in JSON mode](../../../../frontend_core/browser/components/platform-schema-editor.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-label`, `role`, role `status`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-schema-editor');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-schema-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-schema-editor/playwright.spec.py -v
```
