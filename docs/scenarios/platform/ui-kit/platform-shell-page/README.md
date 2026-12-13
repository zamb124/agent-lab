# Страница платформы

Каркас любой страницы: шапка, боковая панель, содержимое. Если адрес не найден, вы увидите понятную страницу 404 с кнопкой домой.

**Component:** `platform-shell-page`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-shell-page--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-shell-page--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-shell-page/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-shell-page/playwright.spec.py -v
make ui-doc
```
