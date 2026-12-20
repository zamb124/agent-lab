# Meeting calendar

## Purpose

`platform-calendar` shows events by day, week or month. You can schedule a meeting and check its guest link from the same view.

## When to use

Set `meetings-only` on the Sync schedule. The server checks channel membership before returning the meetings. Omit the attribute for the full calendar.

## When not to use

To show the calendar over a page, open `platform.calendar`. The modal hosts this component and handles its `dismiss` event.

## Variants and states

The `default` variant shows the Sync schedule. The panel sets `aria-busy` while loading. An empty day offers a create action. If loading fails, retry from the error message.

## Keyboard and accessibility

Use Tab to navigate and Enter or Space to pick a date. Each button announces the full date. The selected day has `aria-pressed` and today has `aria-current="date"`.

## Mobile

A week strip sits above the day view. Choosing another date in the same week reuses the loaded meetings.

## Short example

```html
<platform-calendar meetings-only></platform-calendar>
```

Import `@platform/lib/components/platform-calendar.js` and give the containing panel a height.

## Visual demonstration

[Choosing a day](../../../../../docs/scenarios/platform/ui-kit/platform-calendar/README.en.md) shows the selection on a 390 px screen.
