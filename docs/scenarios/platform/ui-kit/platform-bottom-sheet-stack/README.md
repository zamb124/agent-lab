# Стек нижних шторок

Когда из одной шторки открывается вторая, они выстраиваются стопкой: можно вернуться назад шаг за шагом, ничего не потеряв.

**Component:** `platform-bottom-sheet-stack`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-bottom-sheet-stack--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-bottom-sheet-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-sheet-stack/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet-stack/playwright.spec.py -v
make ui-doc
```
