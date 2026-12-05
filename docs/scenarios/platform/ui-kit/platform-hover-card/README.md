# Карточка при наведении

Наведите курсор на клиента или сотрудника — всплывёт карточка с ключевой информацией, не нужно никуда переходить.

**Component:** `platform-hover-card`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-hover-card--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-hover-card--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-hover-card/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-hover-card/playwright.spec.py -v
make ui-doc
```
