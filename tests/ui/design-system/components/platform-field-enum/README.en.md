# Field Enum

`platform-field-enum` is imported from `@platform/lib/components/fields/platform-field-enum.js`. Contract sources: `core/frontend/static/lib/components/fields/platform-field-enum.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for field enum. The control uses `input[role=combobox]`.

## When to use

- Use `platform-field-enum` for the field enum interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/fields/platform-field-enum.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-field-enum` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `mode`, `disabled`, `config`, `placeholder`, `fieldFeedback`.
- The list adds a blank option by default. Set `config.allowBlank: false` when a choice is required or the catalog provides its own reset option.
- With `config.remote: true` the field emits `enum-search` with `detail.query` on open and input. Pass matches and the current selection in `config.values`. Use `config.loading` and `config.failed` for search feedback and `config.valueLabel` to label the ID below each result. Only explicit selection commits a change. Escape and blur preserve the previous selection.
- Internal render state: `_filterQuery`, `_listOpen`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `select`, `platform-icon`, `input`, `button`, `platform-popover`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The test follows `platform-field` through to `input[role=combobox]`. Clearing the error preserves focus. Disabling the field blocks input.

## Keyboard and accessibility

In edit mode, `fieldFeedback` passes errors and hints through nested shadow roots to the focused control. An error takes priority and sets `aria-invalid`. Clearing it restores the hint in `aria-description` when present.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-field-enum');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/ui/design-system/components/platform-field-enum/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-enum/playwright.spec.py -v
```
