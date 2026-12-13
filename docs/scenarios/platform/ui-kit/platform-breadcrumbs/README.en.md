# Хлебные крошки

Цепочка вверху страницы показывает, где вы находитесь: «Документы → Договоры → Договор № 15». Нажмите на любой элемент — и вернётесь туда мгновенно.

**Component:** `platform-breadcrumbs`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-breadcrumbs--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-breadcrumbs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-breadcrumbs/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-breadcrumbs/playwright.spec.py -v
make ui-doc
```
