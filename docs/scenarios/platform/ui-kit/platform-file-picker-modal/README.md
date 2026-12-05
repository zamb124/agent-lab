# Окно выбора файла

Загрузить файл просто: перетащите его в окно или выберите на компьютере. Можно вставить и ссылку на файл.

**Component:** `platform-file-picker-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-file-picker-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-file-picker-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-picker-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
make ui-doc
```
