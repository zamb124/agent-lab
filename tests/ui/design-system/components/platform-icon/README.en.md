# Icon

`platform-icon` is imported from `@platform/lib/components/platform-icon.js`. Contract sources: `core/frontend/static/lib/components/platform-icon.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-icon.spec.ts`.

## Purpose

The component provides the shared platform interface for icon.

## When to use

- Use `platform-icon` for the icon interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-icon.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-icon` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `name`, `imageUrl`, `size`, `filled`, `colored`, `fileIcon`.
- The implementation emits no component-specific DOM events.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Shared icon requests, changes to cached assets, and a labelled button with a decorative SVG are tested. Loading the SVG preserves the button and glyph dimensions.

## Keyboard and accessibility

For decorative use, set `aria-hidden="true"` on the icon and name the parent action. With `platform-button`, pass `icon` and a descriptive `aria-label`. Use `imageUrl` on its own for an uploaded logo.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-icon');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-icon.spec.ts
uv run pytest tests/ui/design-system/components/platform-icon/playwright.spec.py -v
```
