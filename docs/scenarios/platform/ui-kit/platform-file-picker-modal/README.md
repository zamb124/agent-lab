# Окно выбора файла

Загрузить файл просто: перетащите его в окно или выберите на компьютере. Можно вставить и ссылку на файл.

**Component:** `platform-file-picker-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-file-picker-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-file-picker-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-picker-modal/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-picker-modal/playwright.spec.py -v
make ui-doc
```
