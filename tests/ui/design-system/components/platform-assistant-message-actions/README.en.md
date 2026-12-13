# Assistant Message Actions

`platform-assistant-message-actions` is imported from `@platform/lib/components/platform-assistant-message-actions.js`. Contract sources: `core/frontend/static/lib/components/platform-assistant-message-actions.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for assistant message actions. The implementation renders a `platform-assistant-message-actions` and its related child elements.

## When to use

- Use `platform-assistant-message-actions` for the assistant message actions interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-assistant-message-actions.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-assistant-message-actions` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `text`, `voiceBaseUrl`, `credentials`, `getHeaders`, `showEdit`, `tone`.
- Internal render state: `_busyPlay`, `_busyCopy`.
- DOM events emitted by the implementation: `compose-edit`, `copy`, `play-ended`, `play-started`.
- Significant rendered elements: `platform-assistant-message-actions`, `audio`, `platform-icon`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. Template accessibility is expressed through `aria-label`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-assistant-message-actions');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-assistant-message-actions/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-assistant-message-actions/playwright.spec.py -v
```
