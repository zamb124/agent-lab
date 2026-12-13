# Calendar Modal

`platform-calendar-modal` is imported from `@platform/lib/components/platform-calendar-modal.js`. Contract sources: `core/frontend/static/lib/components/platform-calendar-modal.ts`, `manifest.yaml`, and `contract.spec.ts`.

## Purpose

The component provides the shared platform interface for calendar modal. The implementation renders a `button` and its related child elements.

## When to use

- Use `platform-calendar-modal` for the calendar modal interface; it is the canonical implementation shared by all SPAs.
- Import `@platform/lib/components/platform-calendar-modal.js` and select a variant declared in `manifest.yaml`.

## When not to use

- Do not use `platform-calendar-modal` for data that cannot be expressed by the listed public properties.
- Do not rely on keyboard commands, events, or mobile rearrangement absent from the implementation and contract test.
- Do not duplicate its template in an application-local component.

## Public contract

- Internal render state: `_view`, `_anchorDate`, `_saving`, `_syncing`, `_selectedEventId`, `_activeProvider`, `_activeIntegrationId`, `_integrationsMenuOpen`, `_integrationModalProvider`, `_eventDialogOpen`, `_showDescriptionField`, `_uploadingAttachments`, `_eventAttachments`, `_eventMetadata`, `_selectedEventSource`, `_selectedEventKind`, `_selectedEventNamespace`, `_attendeeDraft`, `_attendeeDropdownOpen`, `_eventForm`, `_integrationForm`, `_isCompactLayout`, `_dateSheetOpen`, `_dateSheetMonthRef`, `_eventDeepLink`, `_dragEvent`, `_dragGhostTop`, `_dragGhostLeft`, `_pendingAttachmentUploads`.
- The implementation emits no component-specific DOM events.
- Significant rendered elements: `button`, `platform-icon`, `img`, `input`, `textarea`, `platform-date-picker`, `platform-switch`, `platform-timezone-picker`, `select`, `a`, `platform-mail-calendar-rail`.

## Variants and states

- `default` — the manifest passes no properties; scenarios: `render`.

Contract checks:

- The contract test verifies custom-element registration; it does not fix additional interactive behavior.

## Keyboard and accessibility

The implementation explicitly matches `KeyboardEvent.key` against `Enter`, `Backspace`; this is its keyboard contract. Template accessibility is expressed through `aria-label`.

## Mobile

The implementation contains responsive rules for `(max-width: 768px)`, `(max-width: 1100px)`, `(max-width: 1279px)`, `(max-width: 767px)`. Those conditions change CSS layout only; properties and events remain the same.

## Short example

```js
const element = document.createElement('platform-calendar-modal');
container.append(element);
```

The example uses only properties of the `default` variant from `manifest.yaml`.

## Visual demonstration

`playwright.spec.py` loads the `default` variant through the UIKDS playground, waits for a visible root, and records two named RU/EN steps through `ComponentDocRecorder`.

## Run tests

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
```
