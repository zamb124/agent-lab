# Панель поиска по знаниям

Показывает, какие документы и фрагменты агент нашёл в базе знаний, отвечая на вопрос: ответы всегда можно проверить по источникам.

**Component:** `platform-rag-retrieval-panel`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-rag-retrieval-panel--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-rag-retrieval-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-rag-retrieval-panel/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-rag-retrieval-panel/playwright.spec.py -v
make ui-doc
```
