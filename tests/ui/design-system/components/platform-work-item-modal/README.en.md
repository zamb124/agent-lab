# Linked task

## Purpose

Check a task’s due date and status while keeping the original record open. Close the dialog to continue editing the record.

## When to use

Pass a task ID from a relationship, such as a Flows event. Worktracker owns the data and access checks. `PlatformApp` registers this dialog for each workspace.

## When not to use

Use `buildWorkItemUrl` for a permanent link to the full page. Use `platform-work-item-detail` directly in a workspace with its own side panel.

## Variants and states

The `default` example shows a supply agreement. A loading indicator appears while access is checked. A denied request never reveals a cached task. Switching company closes the dialog.

## Keyboard and accessibility

Press Enter or Space on the task button. Tab moves through the fields. Escape closes the top dialog and restores focus to the button. The arrow at the top opens the full task in another tab.

## Mobile

Tap once to open the bottom sheet. Status and due date precede the description. Long content scrolls within the sheet.

## Short example

```ts
this.openLinkedObject({ kind: 'work_item', id: workItemId, source: 'flows' });
```

## Visual demonstration

The [gallery test](playwright.spec.py) checks the description and due date at 390 pixels. The [browser test](../../../../frontend_core/browser/components/platform-work-item-modal.spec.ts) checks focus and the host URL.
