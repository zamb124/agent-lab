# Политика секретов

Ключи и пароли интеграций хранятся как секреты: здесь видно, кто и как может их использовать. Сами значения никогда не показываются.

**Component:** `platform-variable-secret-policy`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-variable-secret-policy--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-variable-secret-policy--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-variable-secret-policy/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-secret-policy/playwright.spec.py -v
make ui-doc
```
