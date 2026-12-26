# Task details

## Purpose

Shows a Worktracker task’s state, priority, due date, assignee, description and attachments. Worktracker handles commands and updates.

## When to use

Use the inspector in a side panel, on a dedicated page or inside the shared task dialog. Import `@platform/lib/components/platform-work-item-detail.js`.

## When not to use

Use `platform-work-item-badge` for a compact status. To open a task from another service, call `this.openLinkedObject({ kind: 'work_item', id })`. The platform creates the dialog.

## Public contract

Pass `work-item-id` and `layout`. The panel can receive an authorized list record through `.item`. The Links section reads `item.links`. A host can supply `.navigateRelated` and return `true` when it handles a route locally. Other destinations retain a link to the owning service. Files and tasks use their shared viewers. Listen for `work-item-changed` after edits and `close-requested` when the user closes the panel. The page restores focus to the row.

## Variants and states

`panel` has a heading and close button. `page` leaves navigation to the page. `embed` uses the dialog header and checks access again by ID. The editor stays hidden when access is denied. The gallery’s `default` variant shows a supply agreement in progress.

## Keyboard and accessibility

Tab moves between actions and fields. Enter and Space activate buttons. Escape closes the topmost dialog.

## Mobile

Keep the due date and assignee above the description. In a narrow workspace, provide a way to return to the selected list row.

## Short example

```html
<platform-work-item-detail layout="panel" work-item-id="wi-1"></platform-work-item-detail>
```

## Visual demonstration

The [gallery scenario](playwright.spec.py) opens task details. The [panel test](../../../../frontend_core/browser/networkle/tasks-inset.spec.ts) checks selection across viewport sizes and focus on return.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-detail/playwright.spec.py -v
```
