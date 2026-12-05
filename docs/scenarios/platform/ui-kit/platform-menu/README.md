# Выпадающее меню

Меню действий открывается аккуратным списком у кнопки — все пункты на виду, ничего не прячется.

**Component:** `platform-menu`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-menu--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-menu--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-menu/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-menu/playwright.spec.py -v
make ui-doc
```
