# Просмотр файла во весь экран

Файл открывается поверх страницы крупным окном — читайте и изучайте, не теряя место, где работали.

**Component:** `platform-file-viewer-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-file-viewer-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-file-viewer-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-viewer-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
make ui-doc
```
