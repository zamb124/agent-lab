# Офисный редактор

Документы Word, Excel и PowerPoint открываются в полноценном офисном редакторе прямо в браузере — редактируйте вместе с коллегами одновременно.

**Component:** `platform-onlyoffice-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-onlyoffice-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-onlyoffice-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-onlyoffice-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-onlyoffice-host/playwright.spec.py -v
make ui-doc
```
