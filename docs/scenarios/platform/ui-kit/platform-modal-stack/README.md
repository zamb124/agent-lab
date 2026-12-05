# Стопка окон

Если из одного окна открывается другое, они выстраиваются стопкой: верхнее активно, остальные ждут за полупрозрачной шторкой. Закроете верхнее — вернётесь к предыдущему.

**Component:** `platform-modal-stack`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-modal-stack--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-modal-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-modal-stack/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-modal-stack/playwright.spec.py -v
make ui-doc
```
