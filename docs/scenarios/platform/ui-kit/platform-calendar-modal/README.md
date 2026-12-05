# Календарь

Ваши встречи и события в привычном виде календаря на месяц. Дни с событиями отмечены — откройте день, чтобы увидеть подробности.

**Component:** `platform-calendar-modal`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-calendar-modal--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-calendar-modal--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-calendar-modal/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-calendar-modal/playwright.spec.py -v
make ui-doc
```
