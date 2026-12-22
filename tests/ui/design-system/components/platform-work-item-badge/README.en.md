# Task badge

## Purpose

`platform-work-item-badge` identifies a linked Worktracker task by title and status. A NetWorkle row can use it to open a contract review task directly.

## When to use

Pass a task object in `.item` to avoid a second request. If only the ID is available, set `work-item-id`. Provide one source before attaching the element to the page.

## When not to use

Use a regular tag or status label for data unrelated to a task. In a clickable row, place the badge alongside the main button so each action has its own focus target.

## Public contract

The badge is a label by default. Enable `interactive` to open the task in Worktracker. To handle navigation inside the current service, pass an `.openItem` callback that accepts the task ID.

## Variants and states

- `chip` shows the title and a status indicator. The default size is `md`. Use `sm` for a compact label.
- `row` and `card` add the task type, known status, due date and assignee when available. Use `embedded` to remove the badge background.
- The button reports `aria-busy` while loading. It stays disabled if the task is unavailable.

## Keyboard and accessibility

Tab to an interactive badge and press Enter or Space to open the task. In `chip` mode, `aria-describedby` associates a known status with the button. Forced colors replace the dot with a text label.

## Mobile

A single tap opens the task. Mouse hover and keyboard focus can show a preview. To disable previews in a dense list, set `badge.showPreview = false`. The string `"false"` in a Boolean attribute still enables it.

## Short example

```js
import '@platform/lib/components/platform-work-item-badge.js';

const badge = document.createElement('platform-work-item-badge');
badge.item = { work_item_id: 'demo-1', title: 'Review the supply contract', state: 'open' };
badge.interactive = true;
container.append(badge);
```

## Visual demonstration

The [gallery scenario](playwright.spec.py) shows the [manifest](manifest.yaml) variant `default` on the page and in a close-up. [Browser tests](../../../../frontend_core/browser/components/platform-work-item-badge.spec.ts) cover activation, status and preview behavior.

## Running tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-work-item-badge.spec.ts
make test-up
uv run pytest tests/ui/design-system/components/platform-work-item-badge/playwright.spec.py -v
```
