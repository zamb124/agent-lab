# Окно просмотра документа

Любой документ открывается в удобном окне просмотра: платформа сама выбирает лучший способ показать — текст, таблицу, картинку или офисный редактор.

**Component:** `platform-document-viewer-host`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-document-viewer-host--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-document-viewer-host--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-document-viewer-host/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-document-viewer-host/playwright.spec.py -v
make ui-doc
```
