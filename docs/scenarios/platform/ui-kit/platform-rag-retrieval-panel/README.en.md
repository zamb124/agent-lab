# Панель поиска по знаниям

Показывает, какие документы и фрагменты агент нашёл в базе знаний, отвечая на вопрос: ответы всегда можно проверить по источникам.

**Component:** `platform-rag-retrieval-panel`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-rag-retrieval-panel--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-rag-retrieval-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-rag-retrieval-panel/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-rag-retrieval-panel/playwright.spec.py -v
make ui-doc
```
