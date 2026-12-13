# Таблица файлов

Все файлы раздела списком: сортировка по имени, дате, размеру — как в проводнике на компьютере.

**Component:** `platform-file-table`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-file-table--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-file-table--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-table/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-table/playwright.spec.py -v
make ui-doc
```
