# Доска задач

Задачи на доске по колонкам-статусам — как канбан: перетаскивайте карточки, и вся команда видит прогресс.

**Component:** `platform-work-item-board`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-work-item-board--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-work-item-board--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-board/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-board/playwright.spec.py -v
make ui-doc
```
