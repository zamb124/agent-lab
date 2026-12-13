# Пустой раздел

Когда в разделе пока ничего нет, платформа не показывает пустоту, а подсказывает, что здесь будет и с чего начать.

**Component:** `platform-empty-state`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-empty-state--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-empty-state--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-empty-state/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-empty-state/playwright.spec.py -v
make ui-doc
```
