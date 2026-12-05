# Доска задач

Задачи на доске по колонкам-статусам — как канбан: перетаскивайте карточки, и вся команда видит прогресс.

**Component:** `platform-work-item-board`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-work-item-board--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-work-item-board--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-work-item-board/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-work-item-board/playwright.spec.py -v
make ui-doc
```
