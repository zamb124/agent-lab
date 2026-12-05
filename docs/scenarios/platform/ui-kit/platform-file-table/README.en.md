# Таблица файлов

Все файлы раздела списком: сортировка по имени, дате, размеру — как в проводнике на компьютере.

**Component:** `platform-file-table`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-file-table--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-file-table--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-table/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-table/playwright.spec.py -v
make ui-doc
```
