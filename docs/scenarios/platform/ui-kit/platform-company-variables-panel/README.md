# Список переменных компании

Все настройки компании одним списком: что задано, где используется. Поиск помогает быстро найти нужную переменную.

**Component:** `platform-company-variables-panel`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-company-variables-panel--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-company-variables-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-company-variables-panel/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-company-variables-panel/playwright.spec.py -v
make ui-doc
```
