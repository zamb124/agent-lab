# Переключатель разделов

Переключение между двумя-тремя видами — например, «список / плитка» — одной аккуратной полосой сегментов.

**Component:** `platform-segmented-control`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-segmented-control--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-segmented-control--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-segmented-control/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-segmented-control/playwright.spec.py -v
make ui-doc
```
