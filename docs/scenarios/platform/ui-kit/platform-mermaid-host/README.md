# Схемы и диаграммы

Схемы процессов и диаграммы рисуются автоматически из текстового описания — удобно для регламентов и документации.

**Component:** `platform-mermaid-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-mermaid-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-mermaid-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-mermaid-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-mermaid-host/playwright.spec.py -v
make ui-doc
```
