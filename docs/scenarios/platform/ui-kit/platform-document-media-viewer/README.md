# Просмотр видео и аудио

Видео и аудио файлы проигрываются прямо в браузере — смотрите записи встреч, не скачивая их.

**Component:** `platform-document-media-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-document-media-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-document-media-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-media-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-media-viewer/playwright.spec.py -v
make ui-doc
```
