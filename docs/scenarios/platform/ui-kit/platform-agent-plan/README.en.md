# План работы агента

Когда агент выполняет для вас сложную задачу, он показывает план: какие шаги уже сделаны, что делает сейчас и что осталось. Вы всегда видите, на каком этапе работа.

**Component:** `platform-agent-plan`  
**Variant:** `default`

## Step 1. Open the default variant

The component is shown exactly as it appears in the application. Look at its state — this is what the user sees.

![Step 1](platform-agent-plan--01-default-visible.png)

## Step 2. Verify the visual result

The screenshot captures how the component actually looks — use it to check that everything is in place.

![Step 2](platform-agent-plan--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-agent-plan/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-agent-plan/playwright.spec.py -v
make ui-doc
```
