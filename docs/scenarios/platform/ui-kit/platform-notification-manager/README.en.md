# Колокольчик уведомлений

Все важные события — новые задачи, ответы клиентов, завершение автоматики — собираются у колокольчика. Цифра показывает, сколько непрочитанных.

**Component:** `platform-notification-manager`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-notification-manager--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-notification-manager--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-notification-manager/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-notification-manager/playwright.spec.py -v
make ui-doc
```
