# Choose your task

## Purpose

Lists five tasks per page, including completed tasks, created by the signed-in user in the active company.

## When to use

Use in a personal workspace when the next step requires a task created by the user.

## When not to use

Do not use for assigned tasks, public embeds or shared history. Recheck ownership on the server for each action. A session with a personal task picker or card cannot be shared by link, even for viewing.

## Variants and states

The `default` variant loads page one. On failure the stale card disappears. Retry reads the task again. The empty list links to tasks. For more than five tasks, the heading includes the page number. Previous and Next open adjacent pages. From page three onward, Back to start opens the first page. Each move refreshes the list and focuses the heading.

When the server denies access, the picker clears the list, selection and page position. Focus moves to the access warning. After access is restored, choose “Check access” to load the first page again.

## Keyboard and accessibility

Tab focuses a row. Enter or Space refreshes the status and focuses the heading. Only the review button sends an action. Return to the same page to pick another task. Both text and color convey task status.

## Mobile

Titles and dates wrap. Tap anywhere on the row.

## Short example

Import `@platform/lib/components/platform-work-item-picker.js` and pass the personal workspace from Flow UI, the locale, the platform origin and the `choose` callback.

```ts
html`<platform-work-item-picker .workspace=${workspace} .displayLocale=${locale} .platformOrigin=${origin}
    .actionLabel=${reviewLabel} .hint=${statusHint} .busy=${sending} .choose=${requestReview}></platform-work-item-picker>`
```

## Visual demonstration

[Choose your task](../../../../../docs/scenarios/platform/ui-kit/platform-work-item-picker/README.en.md)
