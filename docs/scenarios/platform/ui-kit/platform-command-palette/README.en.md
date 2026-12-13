# Командная строка (Ctrl+K)

Нажмите Ctrl+K — и начните печатать, что ищете: документ, клиента или действие. Платформа найдёт и сразу откроет. Самый быстрый способ навигации.

**Component:** `platform-command-palette`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-command-palette--01-default-visible.png)

## Step 2. Find the Documents section

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-command-palette--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-command-palette/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-command-palette/playwright.spec.py -v
make ui-doc
```
