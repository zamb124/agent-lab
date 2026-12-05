# Просмотр изображений

Картинки и фото открываются на весь экран: можно приблизить, повернуть, листать — не скачивая на компьютер.

**Component:** `platform-document-image-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-document-image-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-document-image-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-image-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-image-viewer/playwright.spec.py -v
make ui-doc
```
