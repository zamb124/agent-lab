# Версия платформы

Внизу страницы видно текущую версию платформы — полезно, когда пишете в поддержку: мы сразу поймём, с какой версией вы работаете.

**Component:** `platform-deployment-version`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-deployment-version--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-deployment-version--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-deployment-version/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-deployment-version/playwright.spec.py -v
make ui-doc
```
