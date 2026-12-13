# Таблица данных

Большие таблицы — остатки, прайсы, реестры — открываются быстрой таблицей с поиском и фильтрами по колонкам, как в привычных электронных таблицах.

**Component:** `platform-data-table-host`  
**Variant:** `default`

## Шаг 1. Откройте таблицу данных

Приложение открывает файл таблицы — компонент загружает схему и первые строки с сервера. Здесь — живой прайс-лист магазина.

![Step 1](platform-data-table-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Строки и колонки читаются с сервера постранично — таблица остаётся быстрой даже на миллионах записей. Поиск и фильтры — в шапке колонок.

![Step 2](platform-data-table-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-data-table-host/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-data-table-host/playwright.spec.py -v
make ui-doc
```
