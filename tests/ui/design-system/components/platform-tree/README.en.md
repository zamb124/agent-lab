# Tree

`platform-tree` is imported from `@platform/lib/components/platform-tree.js`. Contract sources: `core/frontend/static/lib/components/platform-tree.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-tree.spec.ts`.

## Purpose

The component provides the shared platform interface for tree. The implementation renders a `platform-tree` and its related child elements.

## When to use

- Use `platform-tree` for the tree interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-tree.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-tree` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- The implementation declares no component-specific reactive properties.
- Public methods: `revealNode`, `isExpanded`, `setExpanded`.
- DOM events emitted by the implementation: `tree-toggle`, `tree-select`, `tree-action`, `tree-move`.
- Significant rendered elements: `platform-tree`, `platform-popover`, `platform-menu`, `button`, `platform-icon`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract runs the browser scenarios in [`platform-tree.spec.ts`](../../../../frontend_core/browser/components/platform-tree.spec.ts).

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, `ArrowDown`, `ArrowUp`, `ArrowLeft`, `ArrowRight`, ` `; this is its keyboard contract. Template accessibility is expressed through `role`, `aria-label`, `tabindex`, `aria-level`, `aria-selected`, `aria-expanded`, `aria-hidden`, `aria-haspopup`, role `tree`, role `menu`, role `treeitem`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-tree');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-tree.spec.ts
uv run pytest tests/ui/design-system/components/platform-tree/playwright.spec.py -v
```
