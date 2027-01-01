# Button

`platform-button` is imported from `@platform/lib/components/platform-button.js`. Contract sources: `core/frontend/static/lib/components/platform-button.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/platform-button.spec.ts`.

## Purpose

The component provides the shared platform interface for button. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-button` for the button interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-button.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-button` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `icon`, `variant`, `disabled`, `loading`, `type`, `density`, `iconOnly`, `block`, `ariaLabel`, `keyShortcuts`, `expandedState`, `pressedState`, `primary`, `accent`, `secondary`, `danger`, `ghost`.
- Use `density="touch"` for a minimum button height and icon button size of `--control-min-tap-target`.
- Use `compactIconAction` from `button.styles.ts` for native links and buttons in the same row. Both match `platform-button icon-only density="compact"` and keep a circular touch target.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-spinner`.

## Variants and states

- `default` renders a primary action with a visible label. Reserve it for the main next step. Use `secondary` for an alternative and `danger` for an explicitly named destructive action.
- `disclosure` uses `ghost` and forwards `aria-expanded` to the native button. Bind it to the panel state. Omit it on ordinary commands.
- A fine pointer changes the fill on hover. A press changes tone immediately and replaces the edge on filled buttons. The label stays in place. `loading` disables the native target and sets `aria-busy`. The spinner replaces the label after 100 ms without changing the width.

## Keyboard and accessibility

The native button receives `aria-haspopup`. Set it to `menu` for a command list or `dialog` for a panel containing several types of controls.

Use a single click handler. Enter and Space activate the native button. The focus outline remains independent of depth. Supply a descriptive `aria-label` or `title` with `icon`. The browser contract covers both themes, keyboard activation, contrast on filled variants and live changes to reduced motion.

A button placed directly inside `platform-help-hint` keeps its accessible name. The surrounding hint supplies the only tooltip. The native button receives `aria-keyshortcuts`. The command owner handles the shortcut.

## Mobile

With a coarse pointer or no hover, standalone buttons and compact icon actions have a 48 CSS px minimum target. Check the parent for clipping and overlap.

## Short example

```html
<platform-button variant="primary">Save changes</platform-button>
```

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-button.spec.ts
uv run pytest tests/ui/design-system/components/platform-button/playwright.spec.py -v
```
