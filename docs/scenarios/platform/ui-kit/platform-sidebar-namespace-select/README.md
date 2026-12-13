# Выбор пространства

Пространства — это папки верхнего уровня для отделов и проектов. Переключайтесь между ними в верхней части панели.

**Component:** `platform-sidebar-namespace-select`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-sidebar-namespace-select--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-sidebar-namespace-select--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sidebar-namespace-select/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
make ui-doc
```
