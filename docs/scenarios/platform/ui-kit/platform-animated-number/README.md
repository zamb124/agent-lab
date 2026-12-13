# Число с плавной анимацией

Числа на дашбордах и в отчётах не перескакивают резко, а плавно перетекают из одного значения в другое — глазу приятнее, а изменение заметнее.

**Component:** `platform-animated-number`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-animated-number--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-animated-number--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-animated-number/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-animated-number/playwright.spec.py -v
make ui-doc
```
