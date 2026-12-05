# Кнопка

Все кнопки в платформе выглядят и ведут себя одинаково: главная — фиолетовая, опасное действие — красное, второстепенные — спокойные. Вы всегда понимаете, что произойдёт по нажатию.

**Component:** `platform-button`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-button--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-button--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-button/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-button/playwright.spec.py -v
make ui-doc
```
