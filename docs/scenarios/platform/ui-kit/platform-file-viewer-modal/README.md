# Просмотр файла во весь экран

Файл открывается поверх страницы крупным окном — читайте и изучайте, не теряя место, где работали.

**Component:** `platform-file-viewer-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-file-viewer-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-file-viewer-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-viewer-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-viewer-modal/playwright.spec.py -v
make ui-doc
```
