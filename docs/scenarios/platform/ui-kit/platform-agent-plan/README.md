# План работы агента

Когда агент выполняет для вас сложную задачу, он показывает план: какие шаги уже сделаны, что делает сейчас и что осталось. Вы всегда видите, на каком этапе работа.

**Component:** `platform-agent-plan`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-agent-plan--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-agent-plan--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-agent-plan/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-agent-plan/playwright.spec.py -v
make ui-doc
```
