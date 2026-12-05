# Расписание автоматики

Когда автоматизация должна запускаться по расписанию — например, отчёт каждый понедельник в 9:00 — здесь это настраивается понятными словами.

**Component:** `platform-cron-field`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-cron-field--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-cron-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-cron-field/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-cron-field/playwright.spec.py -v
make ui-doc
```
