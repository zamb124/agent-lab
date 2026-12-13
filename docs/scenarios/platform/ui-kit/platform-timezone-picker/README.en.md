# Выбор часового пояса

Чтобы встречи и расписания показывались в вашем времени, выберите свой часовой пояс — поиск по городам помогает.

**Component:** `platform-timezone-picker`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-timezone-picker--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-timezone-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-timezone-picker/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-timezone-picker/playwright.spec.py -v
make ui-doc
```
