# Таблица файлов

Все файлы раздела списком: сортировка по имени, дате, размеру — как в проводнике на компьютере.

**Component:** `platform-file-table`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-file-table--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-file-table--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-file-table/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-file-table/playwright.spec.py -v
make ui-doc
```
