# Календарь

Ваши встречи и события в привычном виде календаря на месяц. Дни с событиями отмечены — откройте день, чтобы увидеть подробности.

**Component:** `platform-calendar-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-calendar-modal--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-calendar-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-calendar-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
make ui-doc
```
