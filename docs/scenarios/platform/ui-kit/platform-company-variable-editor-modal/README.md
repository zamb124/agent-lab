# Редактор переменной компании

Переменные — это настройки вашей компании: реквизиты, шаблоны, ключи. В этом окне их удобно добавлять и менять.

**Component:** `platform-company-variable-editor-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-company-variable-editor-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-company-variable-editor-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-company-variable-editor-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-company-variable-editor-modal/playwright.spec.py -v
make ui-doc
```
