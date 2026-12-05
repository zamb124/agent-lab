# Островок контента

Информация группируется в аккуратные карточки-«островки» с закруглениями и тенями — страница читается легко.

**Component:** `platform-island`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-island--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-island--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-island/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-island/playwright.spec.py -v
make ui-doc
```
