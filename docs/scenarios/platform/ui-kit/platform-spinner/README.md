# Индикатор загрузки

Пока данные загружаются, вы видите аккуратную анимацию — платформа никогда не оставляет вас гадать, зависло ли что-то.

**Component:** `platform-spinner`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-spinner--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-spinner--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-spinner/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-spinner/playwright.spec.py -v
make ui-doc
```
