# План работы агента

Когда агент выполняет для вас сложную задачу, он показывает план: какие шаги уже сделаны, что делает сейчас и что осталось. Вы всегда видите, на каком этапе работа.

**Component:** `platform-agent-plan`  
**Variant:** `default`

## Step 1. Open the default variant

The playground loads the variant properties from manifest.yaml. Check the component layout and visible state.

![Step 1](platform-agent-plan--01-default-visible.png)

## Step 2. Verify the visual result

The component root remains visible after rendering. The screenshot records the documented state for visual review.

![Step 2](platform-agent-plan--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-agent-plan/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-agent-plan/playwright.spec.py -v
make ui-doc
```
