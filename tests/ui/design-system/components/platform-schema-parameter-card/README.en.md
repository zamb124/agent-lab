# Schema Parameter Card

`platform-schema-parameter-card` is imported from `@platform/lib/components/schema/platform-schema-parameter-card.js`. Contract sources: `core/frontend/static/lib/components/schema/platform-schema-parameter-card.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-parameter-editing.spec.ts`.

## Purpose

The component provides the shared platform interface for schema parameter card. The implementation renders a `platform-field` and its related child elements.

## When to use

- Use `platform-schema-parameter-card` for the schema parameter card interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/schema/platform-schema-parameter-card.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-schema-parameter-card` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `row`, `index`, `readonly`, `canMoveUp`, `canMoveDown`.
- DOM events emitted by the implementation: `row-change`, `row-move`, `row-remove`.
- Significant rendered elements: `platform-field`, `platform-icon`, `platform-switch`, `platform-button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The schema editor rejects duplicate names and accepts corrections without replacing the neighboring row.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-label`.

## Mobile

The implementation contains responsive rules for `(max-width: 767px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-schema-parameter-card');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-parameter-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-schema-parameter-card/playwright.spec.py -v
```
