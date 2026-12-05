# Просмотр текстовых документов

Текстовые файлы — заметки, прайсы, выгрузки — читаются прямо в браузере с аккуратным форматированием.

**Component:** `platform-document-text-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-document-text-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-document-text-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-text-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-text-viewer/playwright.spec.py -v
make ui-doc
```
