# My agreements and orders

## Purpose

Check the terms as you accepted them, the time and the action you confirmed.

## When to use

Review the terms for a workspace, an invitation or a balance top-up.

## When not to use

Reviewing someone else’s documents or verifying settlement. An order alone does not confirm payment.

## Public contract

Pass the current user ID as `actor` and the interface language as `locale`. The server uses the session to determine access.

## Variants and states

The `default` variant without a user shows the empty state. A signed-in profile supports loading, retry and pages of five items.

## Keyboard and accessibility

Press Tab, then Enter on a heading. Open a record to read the text and download a JSON file.

## Mobile

Long lines wrap. The text scrolls inside a card.

## Short example

```html
<platform-agreement-archive></platform-agreement-archive>
```

## Visual demonstration

Expand the gallery section to see where future documents will appear. The demo does not load personal records.

## Run tests

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-agreement-archive.spec.ts
uv run pytest tests/ui/design-system/components/platform-agreement-archive/playwright.spec.py -v
```
