# Выбор часового пояса

Чтобы встречи и расписания показывались в вашем времени, выберите свой часовой пояс — поиск по городам помогает.

**Component:** `platform-timezone-picker`  
**Variant:** `default`

## Шаг 1. Откройте вариант default

Playground загружает свойства варианта из manifest.yaml. Проверьте компоновку и видимое состояние компонента.

![Step 1](platform-timezone-picker--01-default-visible.png)

## Шаг 2. Проверьте визуальный результат

Корень компонента остаётся видимым после рендера. Снимок фиксирует документированное состояние для визуальной проверки.

![Step 2](platform-timezone-picker--02-default-verified.png)

## Run tests locally

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-timezone-picker/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-timezone-picker/playwright.spec.py -v
make ui-doc
```
