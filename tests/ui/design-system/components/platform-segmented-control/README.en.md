# Segmented Control

`platform-segmented-control` is imported from `@platform/lib/components/platform-segmented-control.js`. Contract sources: `core/frontend/static/lib/components/platform-segmented-control.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-segmented-control.spec.ts`.

## Purpose

Switch one setting between mutually exclusive options. The selected segment keeps its tint and raised edge. Hover changes the background, and pressing adds an inset shadow while the label and hit area stay in place.

## When to use

- Use `platform-segmented-control` for the segmented control interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-segmented-control.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-segmented-control` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `value`, `items`, `density`, `iconOnly`, `fullWidth`, `orientation`, `ariaLabel`, `renderIcon`.
- The caller supplies a distinct `value` and a readable `title` or `label` for each option.
- DOM events emitted by the implementation: `change`, `segment-close`.
- Significant rendered elements: `platform-icon`, `button`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Tests cover selection, disabled options, keyboard focus in both axes and RTL, closing an item and rendering brand icons.

## Keyboard and accessibility

Arrow keys along the group axis move focus and select the next enabled button, wrapping at either end. Home and End select the first and last enabled buttons. Horizontal keys respect RTL. Tab can reach each enabled button, including close. The group uses `aria-pressed` for selection. A new value emits one `change`.

## Mobile

On coarse pointers and on devices without hover, each action has a minimum target of 48 × 48 CSS px. The horizontal group scrolls when space is limited.

## Short example

```js
const element = document.createElement('platform-segmented-control');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-segmented-control.spec.ts
uv run pytest tests/ui/design-system/components/platform-segmented-control/playwright.spec.py -v
```
