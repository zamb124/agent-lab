# Предпросмотр подстановки

Прежде чем отправить, проверьте, как переменные превратятся в реальные значения — сюрпризов не будет.

**Component:** `platform-variable-resolve-preview`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-variable-resolve-preview--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-variable-resolve-preview--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-variable-resolve-preview/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-resolve-preview/playwright.spec.py -v
make ui-doc
```
