# Хлебные крошки

Цепочка вверху страницы показывает, где вы находитесь: «Документы → Договоры → Договор № 15». Нажмите на любой элемент — и вернётесь туда мгновенно.

**Component:** `platform-breadcrumbs`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-breadcrumbs--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-breadcrumbs--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-breadcrumbs/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-breadcrumbs/playwright.spec.py -v
make ui-doc
```
