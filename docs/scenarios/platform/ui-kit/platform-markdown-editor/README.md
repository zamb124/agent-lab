# Редактор заметок

Пишите документы и заметки с форматированием: заголовки, списки, выделение — результат виден сразу.

**Component:** `platform-markdown-editor`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-markdown-editor--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-markdown-editor--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-markdown-editor/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-markdown-editor/playwright.spec.py -v
make ui-doc
```
