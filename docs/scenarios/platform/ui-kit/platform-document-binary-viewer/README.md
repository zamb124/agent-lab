# Просмотр файла любого типа

Если формат файла незнакомый, платформа всё равно покажет основную информацию и предложит скачать файл.

**Component:** `platform-document-binary-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-document-binary-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-document-binary-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-document-binary-viewer/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-document-binary-viewer/playwright.spec.py -v
make ui-doc
```
