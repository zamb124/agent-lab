# Calendar Modal

`platform-calendar-modal` is imported from `@platform/lib/components/platform-calendar-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-calendar-modal.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The modal hosts the Core calendar. Mail, the app shell and Sync share the calendar grid, event editor and date navigation.

## When to use

- Use `platform-calendar-modal` for the calendar modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-calendar-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-calendar-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

Open the full calendar with `this.openModal('platform.calendar')`. The modal contains `<platform-calendar dismissible>` and closes on its `dismiss` event.

For a page like Sync, import `@platform/lib/components/platform-calendar.js` and render `<platform-calendar meetings-only></platform-calendar>`. The server selects meetings for the user’s channels. The two calendars load independent date ranges.

## Variants and states

The default variant opens the modal. Tests cover positioning and contrast for the event palette in both themes, overlapping events, navigation and the embedded meeting editor.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, `Backspace`; this is its keyboard contract. Template accessibility is expressed through `aria-label`.

## Mobile

Up to 767 px, the calendar shows one day and a week strip. Switching days in the loaded week reuses the current data.

## Short example

```ts
this.openModal('platform.calendar');
```

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
```
