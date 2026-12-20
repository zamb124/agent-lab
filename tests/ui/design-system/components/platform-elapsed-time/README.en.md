# Call duration

## Purpose
Displays elapsed time with tabular digits so adjacent actions stay in place.

## When to use
Use in a call or recording header when the start time is known.

## When not to use
For countdowns or finished recordings. Use `formatDurationMs` for fixed durations.

## Public contract
Set the numeric `startedAt` property to Unix time in milliseconds. It defaults to the time the element was created.

## Variants and states
The `default` variant shows minutes and seconds and adds hours when needed. The timer pauses in hidden tabs and recalculates from the start time on return.

## Keyboard and accessibility
The text has no tab stop or live announcements on each tick.

## Mobile
The clock inherits its font size. Allow space for an hour digit on long calls.

## Short example
`<platform-elapsed-time></platform-elapsed-time>`

## Visual demonstration
The gallery shows the start of a call and a call lasting over one hour.

## Run tests
`npm run test:ui-components -- --files tests/ui/design-system/components/platform-elapsed-time/contract.spec.ts`
