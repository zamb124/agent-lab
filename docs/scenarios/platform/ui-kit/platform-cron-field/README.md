# Расписание автоматики

Когда автоматизация должна запускаться по расписанию — например, отчёт каждый понедельник в 9:00 — здесь это настраивается понятными словами.

**Component:** `platform-cron-field`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-cron-field--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-cron-field--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-cron-field/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-cron-field/playwright.spec.py -v
make ui-doc
```
