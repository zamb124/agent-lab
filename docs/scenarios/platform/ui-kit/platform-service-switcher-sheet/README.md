# Меню всех сервисов

Все разделы платформы в одном меню: документы, задачи, склад, магазин, карты — переходите между ними одним нажатием.

**Component:** `platform-service-switcher-sheet`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-service-switcher-sheet--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-service-switcher-sheet--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-service-switcher-sheet/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-service-switcher-sheet/playwright.spec.py -v
make ui-doc
```
