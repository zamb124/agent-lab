# Меню всех сервисов

Все разделы платформы в одном меню: документы, задачи, склад, магазин, карты — переходите между ними одним нажатием.

**Component:** `platform-service-switcher-sheet`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-service-switcher-sheet--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-service-switcher-sheet--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-service-switcher-sheet/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-service-switcher-sheet/playwright.spec.py -v
make ui-doc
```
