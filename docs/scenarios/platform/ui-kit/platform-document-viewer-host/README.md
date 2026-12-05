# Окно просмотра документа

Любой документ открывается в удобном окне просмотра: платформа сама выбирает лучший способ показать — текст, таблицу, картинку или офисный редактор.

**Component:** `platform-document-viewer-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-document-viewer-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-document-viewer-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-viewer-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-viewer-host/playwright.spec.py -v
make ui-doc
```
