# Стопка окон

Если из одного окна открывается другое, они выстраиваются стопкой: верхнее активно, остальные ждут за полупрозрачной шторкой. Закроете верхнее — вернётесь к предыдущему.

**Component:** `platform-modal-stack`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-modal-stack--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-modal-stack--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-modal-stack/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-modal-stack/playwright.spec.py -v
make ui-doc
```
