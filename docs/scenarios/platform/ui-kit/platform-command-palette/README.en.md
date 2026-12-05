# Командная строка (Ctrl+K)

Нажмите Ctrl+K — и начните печатать, что ищете: документ, клиента или действие. Платформа найдёт и сразу откроет. Самый быстрый способ навигации.

**Component:** `platform-command-palette`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-command-palette--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-command-palette--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-command-palette/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-command-palette/playwright.spec.py -v
make ui-doc
```
