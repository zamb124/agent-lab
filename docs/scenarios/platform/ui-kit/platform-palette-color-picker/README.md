# Выбор цвета

Настройте цвет раздела или метки: палитра готовых цветов — один клик, без кодов и значений.

**Component:** `platform-palette-color-picker`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-palette-color-picker--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-palette-color-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-palette-color-picker/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-palette-color-picker/playwright.spec.py -v
make ui-doc
```
