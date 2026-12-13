# План работы агента

Когда агент выполняет для вас сложную задачу, он показывает план: какие шаги уже сделаны, что делает сейчас и что осталось. Вы всегда видите, на каком этапе работа.

**Component:** `platform-agent-plan`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Здесь компонент показан так, как он выглядит в приложении. Посмотрите на его состояние — это то, что увидит пользователь.

![Step 1](platform-agent-plan--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Снимок фиксирует, как компонент выглядит на самом деле — по нему удобно проверить, что всё на своих местах.

![Step 2](platform-agent-plan--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-agent-plan/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-agent-plan/playwright.spec.py -v
make ui-doc
```
