# Версия платформы

Внизу страницы видно текущую версию платформы — полезно, когда пишете в поддержку: мы сразу поймём, с какой версией вы работаете.

**Component:** `platform-deployment-version`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-deployment-version--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-deployment-version--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-deployment-version/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-deployment-version/playwright.spec.py -v
make ui-doc
```
