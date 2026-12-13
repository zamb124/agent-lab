# Empty state

`platform-empty-state` is imported from `@platform/lib/components/platform-empty-state.js`. Contract sources: `core/frontend/static/lib/components/platform-empty-state.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

Use one status for a list while it loads, when empty or when a request fails.

## When to use

Use `compact` in sidebars. Provide a short localized title and a hint explaining the next step.

## When not to use

Keep existing results visible during a refresh. Use the button’s own loading state for a pending action.

## Public contract

`title` provides the status, `hint` explains it and `icon` is decorative. Place actions in the default slot. The component emits no events.

## Variants and states

- `default` shows the icon, title, hint and available actions.
- `compact` reduces spacing and icon size.
- `loading` replaces the icon with three skeleton rows and hides actions until the request finishes.

## Keyboard and accessibility

The title uses `role="status"`. Decorative rows are hidden from screen readers. Slotted controls own focus and activation.

## Mobile

Use compact layout for narrow lists. Reduced motion preferences apply to the entry animation and skeleton.

## Short example

```js
const element = document.createElement('platform-empty-state');
element.icon = 'inbox';
element.title = 'Здесь пока ничего нет';
element.hint = 'Создайте первый документ, и он появится в этом списке';
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-empty-state/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-empty-state/playwright.spec.py -v
```
