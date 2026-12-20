# Number field

## Purpose

Enter a number directly or adjust it with the − and + buttons on the right.

## When to use

Use `<platform-field type="integer">` for counts and `type="number"` for decimal quantities. The field provides a label and a shared focus outline.

## When not to use

Use a text field for identifiers that may start with zero. Use a range control for a value on a bounded scale.

## Public contract

- Public reactive properties: `value`, `mode`, `disabled`, `placeholder`, `integer`, `fieldFeedback`.
- DOM events emitted by the implementation: `change`.
- Significant rendered elements: `input`, `button`.

## Variants and states

The default example shows an editable quantity of 15. In view mode the buttons disappear. Disabled fields keep the number visible and block editing. The browser test `field-number-opacity.spec.ts` checks alignment, accessible labels, decimal precision and disabled states.

## Keyboard and accessibility

Press ↑ or ↓ in the field to change the value by 1 for integers or 0.1 for decimals. A value of 1.25 increases to 1.35. Use Tab to reach the buttons and Enter or Space to activate them.

In edit mode, `fieldFeedback` passes errors and hints through nested shadow roots to the focused control. An error takes priority and sets `aria-invalid`. Clearing it restores the hint in `aria-description` when present.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```html
<platform-field type="integer" mode="edit" label="Quantity" value="15"></platform-field>
```

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-number/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-number/playwright.spec.py -v
```
