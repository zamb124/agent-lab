# Field

`platform-field` is imported from `@platform/lib/components/fields/platform-field.js`. Contract sources: `core/frontend/static/lib/components/fields/platform-field.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/control-matrix.spec.ts`, `tests/frontend_core/browser/components/fields.spec.ts`.

## Purpose

The component provides the shared platform interface for field. The implementation renders a `platform-field-shell` and its related child elements.

## When to use

- Use `platform-field` for the field interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/fields/platform-field.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-field` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `type`, `value`, `mode`, `label`, `disabled`, `config`, `placeholder`, `inputType`, `ariaLabel`, `suggestions`, `hint`, `hintSummary`, `hintDetails`, `hintDocHref`, `hintDocLabel`, `pillDensity`, `pillEmbed`, `error`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `platform-field-shell`, `platform-field-string`, `platform-field-text`, `platform-field-number`, `platform-field-boolean`, `platform-field-date`, `platform-field-enum`, `platform-field-array`, `platform-field-object`, `platform-field-external-refs`, `platform-help-hint`.

## Variants and states

- `default` edits a string with a persistent label.
- `compact` offers a fixed list of statuses using `config.values`.
- Add `on-media` to `platform-field` on a dark video call panel. The field and its dropdown keep a dark background and light text in both themes.
- `dense` displays zero as an integer.
- `error` shows an invalid email address with a message.
- `disabled` prevents editing. `view` displays the saved boolean value.

`mode="edit"` emits `change` with the typed value in `event.detail.value`. Use `input-type="password"` on strings. Set the same density on the adjacent button. The browser contract measures 44, 36 and 32 px controls at 320, 390 and 1440 px in both themes.

## Keyboard and accessibility

The implementation declares no `keydown`/`keyup` handler and creates no custom tab stop. Keyboard interaction belongs to rendered interactive children, when present. Template accessibility is expressed through `role`, role `alert`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-field');
element.mode = 'edit';
element.label = 'Name';
element.placeholder = 'Customer';
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/control-matrix.spec.ts tests/frontend_core/browser/components/fields.spec.ts
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
```
