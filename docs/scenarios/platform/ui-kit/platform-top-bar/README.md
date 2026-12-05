# Верхняя панель на телефоне

На телефоне сверху — панель с кнопкой «назад», названием раздела и главным действием: всё как в привычных мобильных приложениях.

**Component:** `platform-top-bar`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-top-bar--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-top-bar--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-top-bar/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-top-bar/playwright.spec.py -v
make ui-doc
```
