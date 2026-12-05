# Выбор часового пояса

Чтобы встречи и расписания показывались в вашем времени, выберите свой часовой пояс — поиск по городам помогает.

**Component:** `platform-timezone-picker`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-timezone-picker--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-timezone-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-timezone-picker/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-timezone-picker/playwright.spec.py -v
make ui-doc
```
