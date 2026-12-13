# Календарь

Ваши встречи и события в привычном виде календаря на месяц. Дни с событиями отмечены — откройте день, чтобы увидеть подробности.

**Component:** `platform-calendar-modal`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-calendar-modal--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-calendar-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-calendar-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
make ui-doc
```
