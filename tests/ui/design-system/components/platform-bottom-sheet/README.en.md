# Bottom Sheet

`platform-bottom-sheet` is imported from `@platform/lib/components/layout/platform-bottom-sheet.js`. Contract sources: `core/frontend/static/lib/components/layout/platform-bottom-sheet.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for bottom sheet. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-bottom-sheet` for the bottom sheet interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/layout/platform-bottom-sheet.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-bottom-sheet` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `open`, `closing`, `snap`, `heading`, `dismissible`.
- Internal render state: `_sheetId`, `_sheetKind`, `_dragOffset`, `_dragging`.
- Public methods: `renderBody`, `renderHeader`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-icon`.

## Variants and states

The `default` playground opens a sheet with an order filter summary. In the app, register the sheet kind and call `openBottomSheet` from the owning component. The stack controls `open` and `closing`. Use `heading` for the dialog name and `snap` for the half or full layout.

## Keyboard and accessibility

The close button is a native target with an accessible name. Escape and Back address the top layer. With `dismissible` set to false the close button and drag hint disappear. Provide an explicit way to finish the task. The L1 contract checks both policies and closes an unlocked sheet with Space.

## Mobile

Dragging the handle is optional. The close button provides a 48 CSS px target. Check scrolling with the keyboard visible and verify that the safe area stays clear.

## Short example

```ts
this.openBottomSheet('platform.service_switcher')
```

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-sheet/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet/playwright.spec.py -v
```
