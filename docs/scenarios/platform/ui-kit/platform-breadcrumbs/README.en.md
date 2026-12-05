# Хлебные крошки

Цепочка вверху страницы показывает, где вы находитесь: «Документы → Договоры → Договор № 15». Нажмите на любой элемент — и вернётесь туда мгновенно.

**Component:** `platform-breadcrumbs`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-breadcrumbs--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-breadcrumbs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-breadcrumbs/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-breadcrumbs/playwright.spec.py -v
make ui-doc
```
