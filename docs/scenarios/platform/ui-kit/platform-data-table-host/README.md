# Таблица данных

Большие таблицы — остатки, прайсы, реестры — открываются быстрой таблицей с поиском и фильтрами по колонкам, как в привычных электронных таблицах.

**Component:** `platform-data-table-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-data-table-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-data-table-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-data-table-host/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-data-table-host/playwright.spec.py -v
make ui-doc
```
