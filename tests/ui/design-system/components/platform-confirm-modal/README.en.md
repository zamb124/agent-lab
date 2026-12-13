# Confirm Modal

`platform-confirm-modal` is imported from `@platform/lib/components/platform-confirm-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-confirm-modal.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for confirm modal. Its contract test verifies: prompt mode renders platform-field and resolves input value.

## When to use

- Use `platform-confirm-modal` for the confirm modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-confirm-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-confirm-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `title`, `subtitle`, `message`, `variant`, `confirmText`, `cancelText`, `confirmVariant`, `extraText`, `extraVariant`, `hideCancel`, `inputLabel`, `inputValue`, `inputPlaceholder`.
- Public methods: `waitForConfirm`.
- DOM events emitted by the implementation: `cancel`, `confirm`, `extra`.
- Significant rendered elements: `platform-icon`, `button`, `platform-field`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.
- `prompt` — `inputLabel` = `"platform:common.value"`, `inputPlaceholder` = `"https://"`; scenarios: `render`.

Contract checks:

- prompt mode renders platform-field and resolves input value.
- prompt cancel resolves undefined.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`; this is its keyboard contract. Template accessibility is expressed through `aria-hidden`, `role`, `aria-modal`, `aria-labelledby`, `tabindex`, role `dialog`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-confirm-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-confirm-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-confirm-modal/playwright.spec.py -v
```
