# Панель адресов и зон

Адреса точек и зоны обслуживания на карте: редактируйте границы зон доставки прямо на карте.

**Component:** `platform-zone-address-panel`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-zone-address-panel--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-zone-address-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-zone-address-panel/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-zone-address-panel/playwright.spec.py -v
make ui-doc
```
