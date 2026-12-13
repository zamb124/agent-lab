# Дерево разделов

Вложенные разделы показаны деревом: раскрывайте ветки и быстро находите нужное место.

**Component:** `platform-sidebar-nav-tree`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-sidebar-nav-tree--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-sidebar-nav-tree--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sidebar-nav-tree/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar-nav-tree/playwright.spec.py -v
make ui-doc
```
