# Цепочка операций

Для диагностики поддержкой: вся цепочка действий системы по вашему запросу — видно, где и сколько времени занял каждый шаг.

**Component:** `platform-trace-viewer`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-trace-viewer--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-trace-viewer--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-trace-viewer/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-trace-viewer/playwright.spec.py -v
make ui-doc
```
