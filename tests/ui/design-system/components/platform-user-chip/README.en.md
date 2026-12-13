# User Chip

`platform-user-chip` is imported from `@platform/lib/components/platform-user-chip.js`. Contract sources: `core/frontend/static/lib/components/platform-user-chip.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for user chip. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-user-chip` for the user chip interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-user-chip.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-user-chip` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `userId`, `size`, `interactive`, `showWorkCount`.
- Internal render state: `_chipAvatarFallback`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `img`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, ` `; this is its keyboard contract. Template accessibility is expressed through `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-user-chip');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-user-chip/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-user-chip/playwright.spec.py -v
```
