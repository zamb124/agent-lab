# Доска задач

Задачи на доске по колонкам-статусам — как канбан: перетаскивайте карточки, и вся команда видит прогресс.

**Component:** `platform-work-item-board`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-work-item-board--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-work-item-board--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-board/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-board/playwright.spec.py -v
make ui-doc
```
