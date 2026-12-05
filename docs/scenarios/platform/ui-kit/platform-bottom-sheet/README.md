# Нижняя шторка

На телефоне дополнительные действия открываются удобной шторкой снизу экрана — её можно потянуть и смахнуть, как в современных мобильных приложениях.

**Component:** `platform-bottom-sheet`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-bottom-sheet--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-bottom-sheet--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-bottom-sheet/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-bottom-sheet/playwright.spec.py -v
make ui-doc
```
