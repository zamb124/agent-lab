# Sidebar Nav Tree

`platform-sidebar-nav-tree` is imported from `@platform/lib/components/layout/platform-sidebar-nav-tree.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-sidebar-nav-tree.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Purpose

The component provides the shared platform interface for sidebar nav tree. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-sidebar-nav-tree` for the sidebar nav tree interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-sidebar-nav-tree.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-sidebar-nav-tree` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `nodes`, `activeItemId`, `activePath`, `collapsed`, `storageScope`.
- DOM events emitted by the implementation: `pick`.
- Significant rendered elements: `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Overlapping paths select a single leaf. Folding preserves the group name and selection.

## Keyboard and accessibility

There is no component-specific `keydown` handler. The template uses a native `<button>`, so the browser provides Enter/Space activation and disabled behavior. The implementation sets no component-specific `role`/`aria-*` attributes.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-sidebar-nav-tree');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar-nav-tree/playwright.spec.py -v
```
