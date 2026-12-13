# Панель адресов и зон

Адреса точек и зоны обслуживания на карте: редактируйте границы зон доставки прямо на карте.

**Component:** `platform-zone-address-panel`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-zone-address-panel--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-zone-address-panel--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-zone-address-panel/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-zone-address-panel/playwright.spec.py -v
make ui-doc
```
