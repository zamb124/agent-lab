# Field Shell

`platform-field-shell` is imported from `@platform/lib/components/fields/platform-field-shell.js`. Contract sources: `core/frontend/static/lib/components/fields/platform-field-shell.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/fields.spec.ts`.

## Purpose

The component provides the shared platform interface for field shell. The implementation renders a `platform-help-hint` and its related child elements.

## When to use

- Use `platform-field-shell` for the field shell interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/fields/platform-field-shell.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-field-shell` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `label`, `density`, `embed`, `editable`, `disabled`, `multiline`, `fill`, `error`, `hint`, `hintSummary`, `hintDetails`, `hintDocHref`, `hintDocLabel`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `platform-help-hint`.

## Variants and states

- `default` — `label` = `"Field label"`, `editable` = `true`; scenarios: `render`.
- `compact` — `label` = `"Field label"`, `density` = `"compact"`, `editable` = `true`; scenarios: `render`.
- `error` — `label` = `"Field label"`, `error` = `"Validation error"`, `editable` = `true`; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`fields.spec.ts`](../../../../frontend_core/browser/components/fields.spec.ts).

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `aria-label`, `aria-hidden`, `role`, role `alert`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-field-shell');
element["label"] = "Field label";
element["editable"] = true;
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/fields.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-shell/playwright.spec.py -v
```
