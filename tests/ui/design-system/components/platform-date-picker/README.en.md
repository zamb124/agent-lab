# Date Picker

`platform-date-picker` is imported from `@platform/lib/components/platform-date-picker.js`. Contract sources: `core/frontend/static/lib/components/platform-date-picker.ts`, `manifest.yaml`, and `tests/frontend_core/browser/components/date-picker-dialog.spec.ts`.

## Purpose

The component provides the shared platform interface for date picker. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-date-picker` for the date picker interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-date-picker.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-date-picker` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Public reactive properties: `mode`, `selection`, `valueFormat`, `value`, `min`, `max`, `step`, `locale`, `disabled`, `readonly`, `required`, `placeholder`, `label`, `leadingIcon`, `embedded`, `hideTriggerIcon`, `compact`, `open`.
- Internal render state: `_viewYear`, `_viewMonth`, `_focusedDateIso`, `_activeTimeTarget`, `_singleDate`, `_rangeStart`, `_rangeEnd`, `_singleTime`, `_rangeStartTime`, `_rangeEndTime`.
- Public methods: `requestOpen`, `willUpdateOpenState`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-icon`, `input`, `platform-popover`, `platform-field-shell`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- Checks calendar placement in a short viewport, weekday translations and time labels.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Escape`, `Enter`, `ArrowDown`, `ArrowUp`, `ArrowLeft`, `ArrowRight`, `Home`, `End`, `PageUp`, `PageDown`, ` `; this is its keyboard contract. Template accessibility is expressed through `aria-expanded`, `role`, `aria-modal`, `aria-label`, `aria-live`, `tabindex`, `aria-selected`, role `dialog`, role `grid`.

## Mobile

The implementation has no `@media` branch. It uses the same DOM and property contract on narrow and wide screens; its CSS and container determine width and overflow.

## Short example

```js
const element = document.createElement('platform-date-picker');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/date-picker-dialog.spec.ts
uv run pytest tests/ui/design-system/components/platform-date-picker/playwright.spec.py -v
```
