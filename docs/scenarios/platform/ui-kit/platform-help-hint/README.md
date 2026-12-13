# Знак вопроса-подсказка

Маленький значок «?» рядом с настройками: наведите — появится короткое объяснение, что делает этот параметр.

**Component:** `platform-help-hint`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-help-hint--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-help-hint--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-help-hint/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-help-hint/playwright.spec.py -v
make ui-doc
```
