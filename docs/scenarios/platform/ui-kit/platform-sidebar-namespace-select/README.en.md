# Выбор пространства

Пространства — это папки верхнего уровня для отделов и проектов. Переключайтесь между ними в верхней части панели.

**Component:** `platform-sidebar-namespace-select`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-sidebar-namespace-select--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-sidebar-namespace-select--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-sidebar-namespace-select/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
make ui-doc
```
