# Редактор переменной компании

Переменные — это настройки вашей компании: реквизиты, шаблоны, ключи. В этом окне их удобно добавлять и менять.

**Component:** `platform-company-variable-editor-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-company-variable-editor-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-company-variable-editor-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-company-variable-editor-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-company-variable-editor-modal/playwright.spec.py -v
make ui-doc
```
